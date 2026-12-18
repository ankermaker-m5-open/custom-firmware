"""Run stock V3.1.25's own TMC driver code in an emulator (Unicorn) and log
what one TMC register read does: every call into the pin and SoftwareSerial
helpers, reads of the null page, GPIO writes, and prints. This is how the
`pin name is invalid` line was traced (notes.md, "`pin name is invalid`").

The five driver objects are built by stock's own constructor (0x080444ee);
start-up RAM comes from the binary (check_homing.ram_init). Peripherals are
plain memory; the SoftwareSerial bit-timer interrupt is run where the code
waits for it.

boot1's vector table is mapped at address 0 and is not in any file we have,
so the words at 0x08 (NMI handler) and 0x10 (MemManage handler) are inputs;
the defaults are examples only.

Needs: pip install unicorn (in a virtualenv).
Usage: emu_tmc_read.py [driver X|Y|Z|Z2|E0] [reg] [word@0x08] [word@0x10] [--binary PATH]
"""
import os, struct, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from check_homing import DEFAULT_BINARY, ram_init
from unicorn import *
from unicorn.arm_const import *

args = [a for a in sys.argv[1:] if not a.startswith('--binary')]
BIN = next((a.split('=', 1)[1] for a in sys.argv[1:] if a.startswith('--binary=')), DEFAULT_BINARY)
sys.argv = [sys.argv[0], BIN, None] + args
DRIVER = sys.argv[3] if len(sys.argv) > 3 else 'X'
REG = int(sys.argv[4], 0) if len(sys.argv) > 4 else 0
# boot1's vector table is mapped at address 0 and we do not have it: the
# words at 0x08 (NMI handler) and 0x10 (MemManage handler) are inputs.
NMI = int(sys.argv[5], 0) if len(sys.argv) > 5 else 0x08000197
MEMMANAGE = int(sys.argv[6], 0) if len(sys.argv) > 6 else 0x080001a5
BASE = 0x0800C000
OBJS = {'X': 0x20015ae4, 'Y': 0x20015b34, 'Z': 0x20015b84, 'Z2': 0x20015bd4, 'E0': 0x20015c24}

fw = open(BIN, 'rb').read()
uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
uc.mem_map(0x08000000, 0x100000)
uc.mem_write(BASE, fw)
uc.mem_map(0x20000000, 0x40000)
uc.mem_write(0x20000000, ram_init(fw)[0])
uc.mem_map(0x40000000, 0x10000000)     # peripherals as plain memory
uc.mem_map(0xE0000000, 0x100000)
uc.mem_map(0x00000000, 0x1000)
uc.mem_write(0x08, struct.pack('<I', NMI)); uc.mem_write(0x10, struct.pack('<I', MEMMANAGE))
STOP = 0x08000100
uc.mem_write(STOP, b'\x00\xbf' * 8)

heap = [0x20030000]
MILLIS = 0x20018e14
log = []
isr_ctx = []
ISR, ISR_RET = 0x8052fb8, 0x08000200
uc.mem_write(ISR_RET, b'\x00\xbf' * 8)
PRINT_SITES = {0x805ff58: 'pin_mode', 0x805ffcc: 'digital_write', 0x8060010: 'pwm_lookup',
               0x806027c: 'pwm_write', 0x80602d8: 'pwm_80602b0'}
FUNCS = {0x805ff0c: 'pin_mode', 0x805ffa0: 'digital_write', 0x805ffd8: 'pwm_lookup',
         0x8060250: 'pwm_write', 0x80602b0: 'pwm_80602b0', 0x805f7c2: 'sswitch_active',
         0x8052f30: 'sw_stopListening', 0x8053248: 'sw_listen', 0x80531a0: 'sw_write',
         0x8052fb8: 'sw_isr', 0x80532a4: 'sw_timer', 0x8060378: 'timer_enable', 0x8060588: 'timer_setup'}
steps = [0]
stack = []


def rd(a): return struct.unpack('<I', uc.mem_read(a, 4))[0]


def hook_code(uc, addr, size, _):
    steps[0] += 1
    if steps[0] > 3_000_000:
        print('step limit at', hex(addr)); uc.emu_stop(); return
    if addr == 0x805fd3c:                      # malloc(size)
        n = (uc.reg_read(UC_ARM_REG_R0) + 7) & ~7
        uc.reg_write(UC_ARM_REG_R0, heap[0]); heap[0] += n
        uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR)); return
    if addr == 0x805fdf0:                      # port clock check -> ok
        uc.reg_write(UC_ARM_REG_R0, 1)
        uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR)); return
    if addr == 0x8043b64:                      # printf
        p = uc.reg_read(UC_ARM_REG_R0)
        s = bytes(uc.mem_read(p, 80)).split(b'\0')[0].decode('latin1')
        log.append(('print', s.rstrip(), hex(uc.reg_read(UC_ARM_REG_LR) - 1)))
        uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR)); return
    if addr in FUNCS:
        r0, r1 = uc.reg_read(UC_ARM_REG_R0), uc.reg_read(UC_ARM_REG_R1)
        log.append(('call', FUNCS[addr], hex(r0), hex(r1), 'from', hex(uc.reg_read(UC_ARM_REG_LR) - 1)))
    if addr in PRINT_SITES:
        log.append(('INVALID', PRINT_SITES[addr], 'pin', hex(uc.reg_read(UC_ARM_REG_R0))))
    # SoftwareSerial busy-waits for its timer interrupt: run the ISR there
    if addr in (0x8052f4c, 0x8053264, 0x80531b4) and not isr_ctx and rd(0x2000fbc4) != 0:
        isr_ctx.append([uc.reg_read(r) for r in REGS])
        uc.reg_write(UC_ARM_REG_LR, ISR_RET | 1)
        uc.reg_write(UC_ARM_REG_PC, ISR | 1); return
    if addr == ISR_RET and isr_ctx:
        for r, v in zip(REGS, isr_ctx.pop()): uc.reg_write(r, v)
        return


REGS = [UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_R4, UC_ARM_REG_R5,
        UC_ARM_REG_R6, UC_ARM_REG_R7, UC_ARM_REG_R8, UC_ARM_REG_R9, UC_ARM_REG_R10, UC_ARM_REG_R11,
        UC_ARM_REG_R12, UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_CPSR]


def hook_mem(uc, access, addr, size, value, _):
    if addr == MILLIS:                          # time moves on every read
        uc.mem_write(MILLIS, struct.pack('<I', rd(MILLIS) + 1))


def hook_gpio(uc, access, addr, size, value, _):
    port, off = divmod(addr - 0x40020000, 0x400)
    log.append(('GPIO write', f'port {"ABCDEFGHI"[port]} +{off:#x} = {value:#010x}', 'at', hex(uc.reg_read(UC_ARM_REG_PC))))


def hook_null(uc, access, addr, size, value, _):
    log.append(('NULL-page read', hex(addr), 'at', hex(uc.reg_read(UC_ARM_REG_PC))))


uc.hook_add(UC_HOOK_MEM_WRITE, hook_gpio, begin=0x40020000, end=0x400223ff)
uc.hook_add(UC_HOOK_MEM_READ, hook_null, begin=0, end=0xfff)
uc.hook_add(UC_HOOK_CODE, hook_code)
uc.hook_add(UC_HOOK_MEM_READ, hook_mem, begin=MILLIS, end=MILLIS + 3)


def call(fn, *args):
    for r, v in zip((UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3), args):
        uc.reg_write(r, v)
    uc.reg_write(UC_ARM_REG_SP, 0x2003f000)
    uc.reg_write(UC_ARM_REG_LR, STOP | 1)
    uc.emu_start(fn | 1, STOP)


call(0x80444ee)                                 # stock's constructor for the five drivers
for name, o in OBJS.items():
    sw = rd(o + 52)
    print(f'{name}: obj {o:#x} hw {rd(o+48):#x} sw {sw:#x} switch {rd(o+60):#x} '
          f'sw.rx {rd(sw+4):#x} sw.tx {rd(sw+8):#x} sw.flags {uc.mem_read(sw+16,1)[0]:#x}')
log.clear()
obj = OBJS[DRIVER]
vt = rd(obj)
print(f'\nread reg {REG:#x} on {DRIVER} via vtable {vt:#x} -> {rd(vt+4):#x}')
try:
    call(rd(vt + 4) & ~1, obj, REG)
except UcError as e:
    print('stopped:', e, 'pc', hex(uc.reg_read(UC_ARM_REG_PC)), 'lr', hex(uc.reg_read(UC_ARM_REG_LR)),
          'r0..r3', [hex(uc.reg_read(r)) for r in REGS[:4]])
quiet = ('sw_isr', 'timer_enable', 'timer_setup', 'sw_timer')
for e in log:
    if e[0] == 'call' and e[1] in quiet: continue
    if e[0] == 'GPIO write' and 'at 0x80530f8' in ' '.join(map(str, e)): continue   # the bit-banged frame itself
    print(*e)
