//go:build linux

package marlin

import (
	"context"
	"fmt"
	"io"
	"os"
	"syscall"
	"unsafe"
)

// Not in package syscall; the same values on amd64 and mipsle.
const (
	crtscts = 0x80000000
	cbaud   = 0x100f
)

// OpenSerial opens a tty raw at 1 Mbaud, 8N1, no flow control, as the board
// expects. The file stays non-blocking, so Close unblocks a pending Read.
func OpenSerial(path string) func(ctx context.Context) (io.ReadWriteCloser, error) {
	return func(context.Context) (io.ReadWriteCloser, error) {
		f, err := os.OpenFile(path, os.O_RDWR|syscall.O_NOCTTY|syscall.O_NONBLOCK, 0)
		if err != nil {
			return nil, err
		}
		raw, err := f.SyscallConn()
		if err != nil {
			f.Close()
			return nil, err
		}
		var ioErr error
		if err := raw.Control(func(fd uintptr) { ioErr = makeRaw(fd) }); err != nil {
			ioErr = err
		}
		if ioErr != nil {
			f.Close()
			return nil, fmt.Errorf("configure %s: %w", path, ioErr)
		}
		return f, nil
	}
}

func makeRaw(fd uintptr) error {
	var t syscall.Termios
	if err := ioctl(fd, syscall.TCGETS, &t); err != nil {
		return err
	}
	t.Iflag &^= syscall.IGNBRK | syscall.BRKINT | syscall.PARMRK | syscall.ISTRIP |
		syscall.INLCR | syscall.IGNCR | syscall.ICRNL | syscall.IXON | syscall.IXOFF | syscall.IXANY
	t.Oflag &^= syscall.OPOST
	t.Lflag &^= syscall.ECHO | syscall.ECHONL | syscall.ICANON | syscall.ISIG | syscall.IEXTEN
	t.Cflag &^= syscall.CSIZE | syscall.PARENB | syscall.CSTOPB | crtscts | cbaud
	t.Cflag |= syscall.CS8 | syscall.CREAD | syscall.CLOCAL | syscall.B1000000
	t.Cc[syscall.VMIN], t.Cc[syscall.VTIME] = 1, 0
	return ioctl(fd, syscall.TCSETS, &t)
}

func ioctl(fd, req uintptr, t *syscall.Termios) error {
	if _, _, errno := syscall.Syscall(syscall.SYS_IOCTL, fd, req, uintptr(unsafe.Pointer(t))); errno != 0 {
		return errno
	}
	return nil
}
