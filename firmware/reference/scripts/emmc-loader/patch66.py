import sys
f = sys.argv[1]
s = open(f).read()
start = s.index("/* === EMMCREAD") if "/* === EMMCREAD" in s else s.index("/* === EXCLK400")
tail = "\n\treturn 0;\n}"
end = s.index(tail, start) + len(tail)
NEW = r"""/* === EMMCREAD: full-image chunk reader. Init as EXCLK400 (24MHz EXCLK,400kHz)
	 * through CMD7 (card selected), then bump MSC0CDR to EXCLK div1 (~6MHz) and
	 * hand-roll CMD18 multi-block read (raw bounded timeouts, NO udelay/timer/
	 * mmc_block_read -- udelay spins forever when the OST isn't running) of CHUNK
	 * blocks from (chunk_idx*CHUNK) into dst(0xa0000000). chunk_idx<-0xb2401424.
	 * m3=blocks got, m4 bit0=full, j0=sector j1=idx j2=got j3=es:ns. was EXCLK400: MSC0CDR -> 24MHz EXCLK parent, div29 = 400kHz (per linux sdhci-ingenic set_clock <=400k). SDHCI div 0. was SLOWCLK: patch63 + SDCLK div=512 (~20kHz) to test CMD-line sampling. patch61 + CLKGR1 bit16 ungate (ref x2000 soc.c) + clock reg readback. replicate Ingenic halley5 reference board_init_f writes we skipped.
	 *   - Un-gate TCU+OST+others in CPM_CLKGR0
	 *   - DISABLE WDT (writel 0 to 0xb0002004 = WDT_BASE+WDT_TCER). This is why
	 *     patch49-53 hung at 150s: WDT fired ~5-6s into our long CPU spins.
	 *   - CPM_MESTSEL |= 0x7 (pwr-related memory element setup)
	 *   - Then CMD0/CMD1 with much longer polling budget (3000 iters @5ms = 15s).
	 * m1=0x5A01|ready ; m3=(iters<<16)|OCR_MSB ; j1=OCR0 j2=OCRfinal
	 * j3=iter where OCR first==0xffffffff ; j4=last es/ns
	 * if ready: m2=CID3, block0->dst, m4 bit0=bufrdready */
	{
		/* 1) Un-gate TCU(18), OST(20), DDR(31), IPU(30), AHB0(29), APB0(28), RTC(27) */
		u32 clkgr0 = readl(0xb0000020);
		writel(clkgr0 & 0x07ebffff, 0xb0000020);
		/* 2) DISABLE WDT (the real 150s-hang culprit) */
		writel(0, 0xb0002004);
		/* 3) MESTSEL |= 0x7 (power/memory element bits) */
		writel(readl(0xb00000ec) | 0x7, 0xb00000ec);
		writel(readl(0xb0000028) & 0xfffeffff, 0xb0000028);
		j[0] = readl(0xb0000068); /* MSC0CDR */
	}
	{ unsigned int _i; for (_i = 0; _i < 128; _i++) dst[_i] = 0xDEADBEEF; }
	{
		u16 _ca, _ns = 0, _es = 0; u32 _to, _ocr = 0, _ocr0 = 0, _used, _ffat = 0; int _ready = 0;
		u32 MB = 0xb3450000;

		msc_reset(MSC_SW_RST_CMD_BIT); msc_reset(MSC_SW_RST_DAT_BIT);
		{ volatile u32 _d; for (_d = 0; _d < 5000; _d++) ; }  /* ~100ms pre-settle (safe now, no WDT) */
		{ u16 _ck = MSC_INTERNAL_CLK_EN_BIT; u32 _t;
		  msc_writew(MSC_CLK_CTRL_R, 0);
		  writel(0xA020001D, 0xb0000068);
		  _t = 200000; while ((readl(0xb0000068) & (1 << 28)) && --_t) ;
		  { volatile u32 _d; for (_d = 0; _d < 100; _d++) ; }
		  msc_writew(MSC_CLK_CTRL_R, _ck);
		  _t = 200000; while (!(msc_readw(MSC_CLK_CTRL_R) & MSC_INTERNAL_CLK_STABLE_BIT) && --_t) ;
		  _ck |= MSC_SD_CLK_EN_BIT; msc_writew(MSC_CLK_CTRL_R, _ck);
		  { volatile u32 _d; for (_d = 0; _d < 1000; _d++) ; }
		  j[0] = readl(0xb0000068); }

		(void)msc_check_cmd_data_line(0);
		msc_writew(MSC_NORMAL_INT_STAT_R, 0xffff); msc_writew(MSC_ERROR_INT_STAT_R, 0xffff);
		_ca = package_cmd(0, 0, MSC_CMDAT_RESPONSE_NONE);
		msc_writel(MSC_ARGUMENT_R, 0); msc_writew(MSC_CMD_R, _ca);
		_to = 50000; do { _ns = msc_readw(MSC_NORMAL_INT_STAT_R); _es = msc_readw(MSC_ERROR_INT_STAT_R); if ((_ns & MSC_CMD_COMPLETE_STAT_BIT) || _es) break; } while (--_to);
		{ volatile u32 _d; for (_d = 0; _d < 1000; _d++) ; }

		/* 3000 iters @5ms = ~15s polling window — WDT disabled, this can't hang us */
		for (_used = 0; _used < 3000; _used++) {
			msc_writew(MSC_NORMAL_INT_STAT_R, 0xffff); msc_writew(MSC_ERROR_INT_STAT_R, 0xffff);
			_ca = package_cmd(1, 0, MSC_CMDAT_RESPONSE_R3);
			msc_writel(MSC_ARGUMENT_R, 0x40ff8000); msc_writew(MSC_CMD_R, _ca);
			_to = 400000; do { _ns = msc_readw(MSC_NORMAL_INT_STAT_R); _es = msc_readw(MSC_ERROR_INT_STAT_R); if ((_ns & MSC_CMD_COMPLETE_STAT_BIT) || _es) break; } while (--_to);
			_ocr = msc_readl(MSC_RESP01_R);
			if (_used == 0) _ocr0 = _ocr;
			if (_ocr == 0xffffffff) { if (_ffat == 0) _ffat = _used ? _used : 0xffffffff; break; }
			if ((_ocr & 0x80000000) && (_ocr != 0xffffffff)) { _ready = 1; break; }
			{ volatile u32 _d; for (_d = 0; _d < 250; _d++) ; }
		}
		highcap = ((_ocr & 0x60000000) == 0x40000000) ? 1 : 0;
		m[1] = 0x5A010000 | (_ready ? 1 : 0);
		m[3] = (_used << 16) | ((_ocr >> 24) & 0xff);
		j[1] = _ocr0; j[2] = _ocr; j[3] = _ffat; j[4] = ((u32)_es << 16) | _ns;

		if (_ready) {
			msc_reset(MSC_SW_RST_CMD_BIT);
			msc_writew(MSC_NORMAL_INT_STAT_R, 0xffff); msc_writew(MSC_ERROR_INT_STAT_R, 0xffff);
			_ca = package_cmd(2, 0, MSC_CMDAT_RESPONSE_R2);
			msc_writel(MSC_ARGUMENT_R, 0); msc_writew(MSC_CMD_R, _ca);
			_to = 80000; do { _ns = msc_readw(MSC_NORMAL_INT_STAT_R); _es = msc_readw(MSC_ERROR_INT_STAT_R); if ((_ns & MSC_CMD_COMPLETE_STAT_BIT) || _es) break; } while (--_to);
			m[2] = readl(MB + 0x1c);
			msc_reset(MSC_SW_RST_CMD_BIT);
			msc_writew(MSC_NORMAL_INT_STAT_R, 0xffff); msc_writew(MSC_ERROR_INT_STAT_R, 0xffff);
			_ca = package_cmd(3, 0, MSC_CMDAT_RESPONSE_R1);
			msc_writel(MSC_ARGUMENT_R, 0x00010000); msc_writew(MSC_CMD_R, _ca);
			_to = 80000; do { _ns = msc_readw(MSC_NORMAL_INT_STAT_R); _es = msc_readw(MSC_ERROR_INT_STAT_R); if ((_ns & MSC_CMD_COMPLETE_STAT_BIT) || _es) break; } while (--_to);
			msc_reset(MSC_SW_RST_CMD_BIT);
			msc_writew(MSC_NORMAL_INT_STAT_R, 0xffff); msc_writew(MSC_ERROR_INT_STAT_R, 0xffff);
			_ca = package_cmd(7, 0, MSC_CMDAT_RESPONSE_R1);
			msc_writel(MSC_ARGUMENT_R, 0x00010000); msc_writew(MSC_CMD_R, _ca);
			_to = 80000; do { _ns = msc_readw(MSC_NORMAL_INT_STAT_R); _es = msc_readw(MSC_ERROR_INT_STAT_R); if ((_ns & MSC_CMD_COMPLETE_STAT_BIT) || _es) break; } while (--_to);
			/* --- bump clock: EXCLK parent, div1 => 24MHz/((1+1)*2) = ~6MHz (legacy, <=26MHz) --- */
			{ u16 _ck = MSC_INTERNAL_CLK_EN_BIT; u32 _t;
			  msc_writew(MSC_CLK_CTRL_R, 0);
			  writel(0xA0200001, 0xb0000068);
			  _t = 200000; while ((readl(0xb0000068) & (1 << 28)) && --_t) ;
			  { volatile u32 _d; for (_d = 0; _d < 100; _d++) ; }
			  msc_writew(MSC_CLK_CTRL_R, _ck);
			  _t = 200000; while (!(msc_readw(MSC_CLK_CTRL_R) & MSC_INTERNAL_CLK_STABLE_BIT) && --_t) ;
			  _ck |= MSC_SD_CLK_EN_BIT; msc_writew(MSC_CLK_CTRL_R, _ck);
			  { volatile u32 _d; for (_d = 0; _d < 200; _d++) ; } }
			/* --- hand-rolled CMD18 multi-block read (raw timeouts; no udelay) --- */
			{
				u32 _cidx = readl(0xb2401424);
				u32 _bpc  = 16384;                 /* 8 MiB per chunk */
				u32 _sec  = highcap ? (_cidx * _bpc) : (_cidx * _bpc * 512);
				u32 _nob, _got = 0; int _derr = 0; u32 *_dp = dst;
				msc_reset(MSC_SW_RST_CMD_BIT); msc_reset(MSC_SW_RST_DAT_BIT);
				(void)msc_check_cmd_data_line(18);
				msc_writew(MSC_BLOCKSIZE_R, 0x200); msc_writew(MSC_BLOCKCOUNT_R, (u16)_bpc);
				msc_set_xfer_bus_width(bus_width);
				{ u16 xm = msc_readw(MSC_XFER_MODE_R);
				  xm |= (MSC_BLOCK_COUNT_ENABLE_BIT | MSC_DATA_XFER_DIR_BIT | MSC_AUTO_CMD12_ENABLE | MSC_MULTI_BLK_SEL_BIT);
				  msc_writew(MSC_XFER_MODE_R, xm); }
				msc_writew(MSC_NORMAL_INT_STAT_R, 0xffff); msc_writew(MSC_ERROR_INT_STAT_R, 0xffff);
				_ca = package_cmd(18, 0, MSC_CMDAT_RESPONSE_R1) | MSC_DATA_PRESENT_SEL_BIT;
				msc_writel(MSC_ARGUMENT_R, _sec); msc_writew(MSC_CMD_R, _ca);
				_to = 200000; do { _ns = msc_readw(MSC_NORMAL_INT_STAT_R); _es = msc_readw(MSC_ERROR_INT_STAT_R); if ((_ns & MSC_CMD_COMPLETE_STAT_BIT) || _es) break; } while (--_to);
				for (_nob = 0; _nob < _bpc; _nob++) {
					u32 t2 = 2000000; int _c;
					while (!(msc_readw(MSC_NORMAL_INT_STAT_R) & MSC_BUF_RD_READY_STAT_BIT) && --t2) { if (msc_readw(MSC_ERROR_INT_STAT_R)) break; }
					_es = msc_readw(MSC_ERROR_INT_STAT_R);
					if (!t2 || _es) { _derr = 1; break; }
					msc_writew(MSC_NORMAL_INT_STAT_R, MSC_BUF_RD_READY_STAT_BIT);
					for (_c = 0; _c < 128; _c++) *_dp++ = msc_readl(MSC_BUF_DATA_R);
					_got++;
				}
				{ u32 t3 = 2000000; while (!(msc_readw(MSC_NORMAL_INT_STAT_R) & MSC_XFER_COMPLETE_STAT_BIT) && --t3) ; }
				msc_reset(MSC_SW_RST_CMD_BIT); msc_reset(MSC_SW_RST_DAT_BIT);
				m[3] = _got;
				m[4] = 0x5A040000 | ((_got == _bpc && !_derr) ? 1 : 0);
				j[0] = _sec; j[1] = _cidx; j[2] = _got; j[3] = ((u32)_es << 16) | _ns;
			}
		} else {
			m[2] = 0x5ACC0000 | msc_readw(MSC_CLK_CTRL_R); m[4] = readl(MB + 0x24);
		}
	}
	(void)rr; (void)count;
	return 0;
}"""
s = s[:start] + NEW + s[end:]
open(f, "w").write(s)
print("patch66: EMMCREAD hand-rolled CMD18 multi-block (8MiB, ~6MHz, 1-bit, no udelay); idx<-0xb2401424")
