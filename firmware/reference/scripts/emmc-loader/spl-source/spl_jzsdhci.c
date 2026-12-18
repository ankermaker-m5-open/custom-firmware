#include <common.h>
#include <spl.h>
#include <asm/u-boot.h>
#include <fat.h>
#include <version.h>
#include <mmc.h>
#include <asm/arch/mmc.h>
#include <asm/arch/jzsoc.h>

/* OST timer is not reliably running when this SPL is entered over USB, so the
 * normal __udelay() (busy-waits on OST count) can hang. Use CPU busy-loops. */
#undef udelay
#undef mdelay
#include <asm/mipsregs.h>
#define udelay(us) do { volatile unsigned int _u = (unsigned int)(us) * 2u; while (_u--) ; } while (0)
#define mdelay(ms) do { unsigned int _m = (unsigned int)(ms); while (_m--) udelay(1000); } while (0)
#include <asm/io.h>

//#define DEBUG_MSC
//#define DEBUG_DDR_CONTENT

#ifdef DEBUG_MSC
#define msc_debug	printf
#else
#define msc_debug(fmt, args...) do { }while(0)
#endif

/* global variables */
static uint32_t io_base = MSC0_BASE;
static int highcap = 0;
static u8 __mmc_zero_resp[20] = {0};

#define MSC_BUS_WIDTH_1            0
#define MSC_BUS_WIDTH_4            2
#define MSC_BUS_WIDTH_8            3

#if defined(CONFIG_SPL_JZ_MSC_BUS_8BIT)
static uint32_t bus_width = MSC_BUS_WIDTH_8;
#else
/* static uint32_t bus_width = MSC_BUS_WIDTH_4;*/
static uint32_t bus_width = MSC_BUS_WIDTH_1;
#endif

static uint32_t msc_readl(uint32_t off)
{
	return readl(io_base + off);
}
static uint16_t msc_readw(uint32_t off)
{
	return readw(io_base + off);
}
static uint16_t msc_readb(uint32_t off)
{
	return readb(io_base + off);
}

static void msc_writel(uint32_t off, uint32_t value)
{
	writel(value, io_base + off);
}
static void msc_writew(uint32_t off, uint32_t value)
{
	writew(value, io_base + off);
}
static void msc_writeb(uint32_t off, uint32_t value)
{
	writeb(value, io_base + off);
}

static void msc_reset(u8 mask)
{
	u32 timeout = 2000;

	msc_writeb(MSC_SW_RST_R, mask);
	while((msc_readb(MSC_SW_RST_R) & mask) && --timeout) {
		udelay(10);
	}

//	if(!timeout)
//		printf("mshc host reset=0x%x fail!\n", mask);
}

static void mmc_init_host(void)
{
	msc_reset(MSC_SW_RST_ALL_BIT);

	msc_writew(MSC_NORMAL_INT_STAT_EN_R, 0xffff);
	msc_writew(MSC_ERROR_INT_STAT_EN_R, 0xffff);

	msc_writeb(MSC_TOUT_CTRL_R, 0xe);

	/* SDHCI bus power: select 3.3V then assert SD bus power (VDD1).
	 * Without this the controller never drives CMD/DAT -> cmd timeout. */
	msc_writeb(MSC_PWR_CTRL_R, MSC_SD_BUS_VOL_VDD1_V_3_3);
	msc_writeb(MSC_PWR_CTRL_R, MSC_SD_BUS_VOL_VDD1_V_3_3 | MSC_SD_BUS_PWR_VDD1_BIT);
	mdelay(2);
}

static void msc_clk_switch(int high_frq)
{
	/* SDHCI clock: SDCLK = base / (2 * div). Low clock for identification,
	 * faster for data. (Original stub never set a divider/waited stable,
	 * so the card got no usable clock when the ROM had not pre-clocked it.) */
	u16 clk;
	u32 to;
	unsigned int div = high_frq ? 4 : 64;  /* low ~375kHz (was 256=~97kHz) for eMMC init */

	msc_writew(MSC_CLK_CTRL_R, 0);                 /* stop clock */
	clk = ((div & 0xff) << 8) | (((div >> 8) & 0x3) << 6);
	clk |= MSC_INTERNAL_CLK_EN_BIT;
	msc_writew(MSC_CLK_CTRL_R, clk);               /* enable internal clock */

	to = 2000;
	while(!(msc_readw(MSC_CLK_CTRL_R) & MSC_INTERNAL_CLK_STABLE_BIT) && --to)
		udelay(1);

	clk |= MSC_SD_CLK_EN_BIT;
	msc_writew(MSC_CLK_CTRL_R, clk);               /* enable card clock */
	udelay(100);
}

#ifdef DEBUG_MSC
static u32 cmd_err_stat_check(void)
{
	if(msc_readw(MSC_ERROR_INT_STAT_R) \
			& (MSC_CMD_TOUT_ERR_STAT_BIT \
			| MSC_CMD_CRC_ERR_STAT_BIT \
			| MSC_CMD_END_BIT_ERR_STAT_BIT \
			| MSC_CMD_IDX_ERR_STAT_BIT)){
		msc_debug("[ERROR]:Command check Error!!!\n");
		dump_error_status();
		msc_writew(MSC_ERROR_INT_STAT_R, 0xffff);
		return -1;
	}
	return 0;
}

static u32 xfer_err_stat_check(void)
{
	if(msc_readw(MSC_ERROR_INT_STAT_R) \
			& (MSC_DATA_TOUT_ERR_STAT_BIT \
			| MSC_DATA_CRC_ERR_STAT_BIT)){
		msc_debug("[ERROR]:Data Xfer Error!!!\n");
		dump_error_status();
		msc_writew(MSC_ERROR_INT_STAT_R, 0xffff);
		return -1;
	}
	return 0;
}
#endif

static u32 wait_cmd_complete(void)
{
	u32 timeout = 4000;

	while(!(msc_readw(MSC_NORMAL_INT_STAT_R) \
				& MSC_CMD_COMPLETE_STAT_BIT) && --timeout){
		udelay(10);
	}

	if(!timeout)
		return -1;

	msc_writew(MSC_NORMAL_INT_STAT_R, MSC_CMD_COMPLETE_STAT_BIT);

	return 0;
}

static u32 wait_xfer_complete(void)
{
	u32 timeout = 2000;

	while(!(msc_readw(MSC_NORMAL_INT_STAT_R) \
				& MSC_XFER_COMPLETE_STAT_BIT) && --timeout){
		udelay(10);
	}

	if(!timeout)
		return -1;

	msc_writew(MSC_NORMAL_INT_STAT_R, MSC_XFER_COMPLETE_STAT_BIT);

	return 0;
}

static u32 wait_buf_rb(void)
{
	unsigned int timeout = 2000;

	while(!(msc_readw(MSC_NORMAL_INT_STAT_R) \
				& MSC_BUF_RD_READY_STAT_BIT) && --timeout){
		udelay(10);  //1 block read time
	}

	if(!timeout)
		return -1;

	msc_writew(MSC_NORMAL_INT_STAT_R, MSC_BUF_RD_READY_STAT_BIT);

	return 0;
}
static u16 package_cmd(u32 cmdidx, u32 cmdat, u32 rtype)
{
	u16 cmd = 0;

	cmd |= cmdidx << MSC_CMD_INDEX_LBIT;

	switch (rtype) {
		case MSC_CMDAT_RESPONSE_NONE:
			cmd &= ~MSC_CMD_IDX_CHK_ENABLE_BIT;
			cmd	&= ~MSC_CMD_CRC_CHK_ENABLE_BIT; //command index & crc check disable
			break;
		case MSC_CMDAT_RESPONSE_R1:
		case MSC_CMDAT_RESPONSE_R7:
			cmd |= MSC_CMD_IDX_CHK_ENABLE_BIT | MSC_CMD_CRC_CHK_ENABLE_BIT;
			cmd &= ~MSC_RESP_TYPE_SELECT_MASK;
			cmd |= MSC_RESP_TYPE_SELECT_RESP_LEN_48; //length 48
			break;
		case MSC_CMDAT_RESPONSE_R1b:
			cmd |= MSC_CMD_IDX_CHK_ENABLE_BIT | MSC_CMD_CRC_CHK_ENABLE_BIT;
			cmd &= ~MSC_RESP_TYPE_SELECT_MASK;
			cmd |= MSC_RESP_TYPE_SELECT_RESP_LEN_48B; //length 48B
			break;
		case MSC_CMDAT_RESPONSE_R2:
			cmd &= ~(MSC_CMD_IDX_CHK_ENABLE_BIT | MSC_CMD_CRC_CHK_ENABLE_BIT);
			cmd &= ~MSC_RESP_TYPE_SELECT_MASK;
			cmd |= MSC_RESP_TYPE_SELECT_RESP_LEN_136; //length 136
			break;
		case MSC_CMDAT_RESPONSE_R3:
		case MSC_CMDAT_RESPONSE_R6:
			cmd &= ~(MSC_CMD_IDX_CHK_ENABLE_BIT | MSC_CMD_CRC_CHK_ENABLE_BIT);
			cmd &= ~MSC_RESP_TYPE_SELECT_MASK;
			cmd |= MSC_RESP_TYPE_SELECT_RESP_LEN_48; //length 48
			break;
		default:
			break;
	}

	return cmd;
}

static  u8* msc_get_resp(void)
{
	static u8 resp[20] = {0};
	u32 RESP_ARRAY[4];
	u32 words, i, j;

	memset(RESP_ARRAY, 0, sizeof(RESP_ARRAY));
	RESP_ARRAY[3] = msc_readl(MSC_RESP01_R);
	RESP_ARRAY[2] = msc_readl(MSC_RESP23_R);
	RESP_ARRAY[1] = msc_readl(MSC_RESP45_R);
	RESP_ARRAY[0] = msc_readl(MSC_RESP67_R);

	words = 1; //low lost eight
	memset(resp, 0, sizeof(u8)*20);
	for(i = 4; i > 0; i--){
		for(j = 0; j < 4; j++){
			resp[words] = (RESP_ARRAY[i - 1] & (0xff << j * 8)) >> j * 8;
			words++;
		}
	}

	return resp;
}

static u32 msc_check_cmd_data_line(u32 cmdidx)
{
	unsigned int mask = 0;
	unsigned int timeout = 100;

	mask = MSC_CMD_INHIBIT_BIT | MSC_CMD_INHIBIT_DAT_BIT;

	/* We shouldn't wait for data inihibit for stop commands, even
	   though they might use busy signaling */
	if (cmdidx == MMC_CMD_STOP_TRANSMISSION)
		mask &= ~MSC_CMD_INHIBIT_DAT_BIT;

	while (msc_readl(MSC_PSTATE_REG) & mask) {
		if (timeout == 0)
			return -1;

		timeout--;
		udelay(50);
	}

	return 0;
}

static u8* mmc_cmd(u32 cmdidx, u32 arg, u32 cmdat, u32 rtype)
{
	u16 cmd_args;
	u8 *resp = NULL;

	if(msc_check_cmd_data_line(cmdidx))
		goto exit;

	cmd_args = package_cmd(cmdidx, cmdat, rtype);
	cmd_args |= cmdat;

	msc_writel(MSC_ARGUMENT_R, arg);
	msc_writew(MSC_CMD_R, cmd_args);

	msc_debug("cmdidx=%d, cmd_args=0x%x, arg=0x%x, response=R%d\n", cmdidx, cmd_args, arg, rtype);

	if(wait_cmd_complete())
		goto exit;

#ifdef DEBUG_MSC
	if(cmd_err_stat_check())
		goto exit;
#endif
	resp = msc_get_resp();


exit:
	if(!(cmdat & MSC_DATA_PRESENT_SEL_BIT)) {
		msc_reset(MSC_SW_RST_CMD_BIT);
		msc_reset(MSC_SW_RST_DAT_BIT);
	}

	return resp ? resp : __mmc_zero_resp;
}

static void msc_set_xfer_bus_width(unsigned int buswidth)
{
	u32 val;

	/* bus width */
	val = msc_readb(MSC_HOST_CTRL1_R);

	switch (buswidth) {
		case MSC_BUS_WIDTH_1:
			val &= ~MSC_DAT_XFER_WIDTH_BIT;  //1bit mode
			break;
		case MSC_BUS_WIDTH_4:
			val |= MSC_DAT_XFER_WIDTH_BIT;  //4bit mode
			break;
		case MSC_BUS_WIDTH_8:
			val |= MSC_EXT_DAT_XFER_BIT;  //8bit mode
			break;
		default:
			val &= ~MSC_DAT_XFER_WIDTH_BIT;  //1bit mode
			break;
	}

	msc_writeb(MSC_HOST_CTRL1_R, val);
}

static u32 mmc_block_read(u32 start, u32 blkcnt, u32 *dst)
{
	u32 cnt, nob;
	u32 cmd_args = 0;
	u32 xfer_data = 0;

	if(blkcnt <= 0)
		return -1;

	if(highcap == 0) {
		/* standard capacity : Bytes addressed */
		cmd_args = start * 512;
	} else {
		/* high capacity: sector addressed */
		cmd_args = start;
	}

	msc_debug("%s-->start: %d \n", __func__, start);
	msc_debug("%s-->blkcnt: %d \n", __func__, blkcnt);
	msc_debug("%s-->dst: 0x%x\n", __func__, dst);
	msc_debug("%s-->bus_width: %d\n", __func__, bus_width);

	nob = blkcnt;
	msc_writew(MSC_BLOCKSIZE_R, 0x200);
	msc_writew(MSC_BLOCKCOUNT_R, nob);

	msc_set_xfer_bus_width(bus_width);
	msc_debug("HOST_CTRL1_R			= %x\n", msc_readb(MSC_HOST_CTRL1_R));

	xfer_data = msc_readw(MSC_XFER_MODE_R);
	xfer_data |= (MSC_BLOCK_COUNT_ENABLE_BIT | MSC_DATA_XFER_DIR_BIT  \
				| MSC_AUTO_CMD12_ENABLE);
	if (1 != blkcnt)
		xfer_data |= MSC_MULTI_BLK_SEL_BIT;

	msc_writew(MSC_XFER_MODE_R, xfer_data);

	mmc_cmd(MMC_CMD_SET_BLOCKLEN, 0x200, 0, MSC_CMDAT_RESPONSE_R1);
	if(1 == blkcnt)
		mmc_cmd(MMC_CMD_READ_SINGLE_BLOCK, cmd_args, MSC_DATA_PRESENT_SEL_BIT, MSC_CMDAT_RESPONSE_R1);
	else
		mmc_cmd(MMC_CMD_READ_MULTIPLE_BLOCK, cmd_args, MSC_DATA_PRESENT_SEL_BIT, MSC_CMDAT_RESPONSE_R1);

	for(; nob > 0; nob--) {
		cnt = 512 / 4;
		if(wait_buf_rb())
			goto err;

		while(cnt--) {
			*dst = msc_readl(MSC_BUF_DATA_R);
			dst++;
		}
	}

	if(wait_xfer_complete())
		goto err;
#ifdef DEBUG_MSC
	if(xfer_err_stat_check())
		goto err;
#endif

err:
	msc_reset(MSC_SW_RST_CMD_BIT);
	msc_reset(MSC_SW_RST_DAT_BIT);
	return blkcnt - nob;
}

static void msc_sync_abort(void)
{
	msc_writeb(MSC_BGAP_CTRL_R, MSC_STOP_BG_REQ_BIT);

	wait_xfer_complete();

	mmc_cmd(12, 0, MSC_CMD_TYPE_ABORT_CMD, MSC_CMDAT_RESPONSE_R1b);

	msc_reset(MSC_SW_RST_CMD_BIT);
	msc_reset(MSC_SW_RST_DAT_BIT);
}


static int sd_found(void)
{
	u8 *resp;
	u32 cardaddr, timeout = 300;
	int rca;

	msc_debug("sd_found\n");
	resp = mmc_cmd(55, 0, 0, MSC_CMDAT_RESPONSE_R1);

	resp = mmc_cmd(41, 0x403f8000, 0, MSC_CMDAT_RESPONSE_R3);

	while (timeout-- && !(resp[4] & 0x80)) {
		mdelay(1);
		resp = mmc_cmd(55, 0, 0, MSC_CMDAT_RESPONSE_R1);
		resp = mmc_cmd(41, 0x403f8000, 0, MSC_CMDAT_RESPONSE_R3);
	}

	if (!(resp[4] & 0x80))
		return -1;

	if((resp[4] & 0x60 ) == 0x40)
		highcap = 1;
	else
		highcap =0;

	resp = mmc_cmd(2, 0, 0, MSC_CMDAT_RESPONSE_R2);
	resp = mmc_cmd(3, 0, 0, MSC_CMDAT_RESPONSE_R6);
	cardaddr = (resp[4] << 8) | resp[3];
	rca = cardaddr << 16;
	resp = mmc_cmd(9, rca, 0, MSC_CMDAT_RESPONSE_R2);

	msc_clk_switch(1);
	resp = mmc_cmd(7, rca, 0, MSC_CMDAT_RESPONSE_R1);
	resp = mmc_cmd(55, rca, 0, MSC_CMDAT_RESPONSE_R1);
	resp = mmc_cmd(6, bus_width, 0, MSC_CMDAT_RESPONSE_R1);

	return 0;
}

static int mmc_found(void)
{
	u8 *resp;
	u32 buswidth_arg, buswidth, timeout = 300;

	msc_debug("mmc_found\n");

	msc_sync_abort();

	resp = mmc_cmd(0, 0, 0, MSC_CMDAT_RESPONSE_NONE);
	resp = mmc_cmd(1, 0x403f8000, 0, MSC_CMDAT_RESPONSE_R3);

	while (timeout-- && !(resp[4] & 0x80)) {
		mdelay(1);
		resp = mmc_cmd(1, 0x403f8000, 0, MSC_CMDAT_RESPONSE_R3);
	}

	if (!(resp[4] & 0x80))
		return -1;

	if((resp[4] & 0x60 ) == 0x40)
		highcap = 1;
	else
		highcap =0;

	resp = mmc_cmd(2, 0, 0, MSC_CMDAT_RESPONSE_R2);
	resp = mmc_cmd(3, 0x10, 0, MSC_CMDAT_RESPONSE_R1);

	msc_clk_switch(1);
	resp = mmc_cmd(7, 0x10, 0, MSC_CMDAT_RESPONSE_R1);

	buswidth = (bus_width - 1) < 0 ? 0 : (bus_width - 1);
	buswidth_arg = 0x3 << 24 | 183 << 16 | buswidth << 8 | 0x1;
	resp = mmc_cmd(6, buswidth_arg, 0, MSC_CMDAT_RESPONSE_R1); /* set buswidth*/

	return 0;
}

static int jzmmc_init(void)
{
	volatile unsigned int *mm = (volatile unsigned int *)0xb2401450;
	u8 *resp;
	u32 ret = 0;

	mm[0] = 0x4A000001; mmc_init_host();
	mm[0] = 0x4A000002; msc_clk_switch(0);
	mm[0] = 0x4A000003; msc_sync_abort();

	mm[0] = 0x4A000004; resp = mmc_cmd(0, 0, 0, MSC_CMDAT_RESPONSE_NONE);
	mm[0] = 0x4A000005; resp = mmc_cmd(8, 0x1aa, 0, MSC_CMDAT_RESPONSE_R1);
	/* capture CMD8 response (R7 echo 0x1aa if card alive) */
	mm[1] = 0x48000000 | (resp[1] << 8) | resp[2];

	mm[0] = 0x4A000006; resp = mmc_cmd(55, 0, 0, MSC_CMDAT_RESPONSE_R1);
	if (resp[1] & 1 << 5) {
		mm[0] = 0x4A000007; resp = mmc_cmd(41, 0x403f8000, 0, MSC_CMDAT_RESPONSE_R3);
		if(*(u32*)resp)
			{ mm[0] = 0x4A000008; ret = sd_found(); }
		else
			{ mm[0] = 0x4A000009; ret = mmc_found(); }
	} else {
		mm[0] = 0x4A00000A; ret = mmc_found();
	}

	mm[0] = 0x4A0000FF; mm[2] = 0x4A020000 | (ret & 0xffff);
	return ret;
}

#ifdef DEBUG_DDR_CONTENT
static int dump_ddr_content(unsigned int *src, int len)
{
	int i;
	volatile unsigned int *p = src;
	for(i=0; i<len/4; i++) {
		msc_debug("%x:%x\n", &p[i], p[i]);
		src++;
	}
}
#endif

extern void flush_cache_all(void);

static int mmc_load_image_raw(unsigned long sector)
{
	int err = 0;
	u32 image_size_sectors;
	struct image_header *header;

	header = (struct image_header *)(CONFIG_SYS_TEXT_BASE -
					 sizeof(struct image_header));

	/* read image header to find the image size & load address */
	err = mmc_block_read(sector, 1, (u32 *)header);
	if (err < 0)
		goto end;

#ifdef DEBUG_DDR_CONTENT
	dump_ddr_content(header, 0x200);
#endif
	spl_parse_image_header(header);

	/* convert size to sectors - round up */
	image_size_sectors = (spl_image.size + 0x200 - 1) / 0x200;

	/* Read the header too to avoid extra memcpy */
	err = mmc_block_read(sector, image_size_sectors,
			     (void *)spl_image.load_addr);

#ifdef DEBUG_DDR_CONTENT
	dump_ddr_content(spl_image.load_addr, 200);
#endif
	flush_cache_all();
end:
#ifdef CONFIG_SPL_LIBCOMMON_SUPPORT
	if (err < 0)
		msc_debug("spl: mmc blk read err - %lu\n", err);
#endif
	return err;
}

void spl_mmc_load_image(void)
{
#ifdef CONFIG_JZ_MMC_MSC0
	io_base = MSC0_BASE;
#endif
#ifdef CONFIG_JZ_MMC_MSC1
	io_base = MSC1_BASE;
#endif
#ifdef CONFIG_JZ_MMC_MSC2
	io_base = MSC2_BASE;
#endif

	jzmmc_init();
	mmc_load_image_raw(CONFIG_SYS_MMCSD_RAW_MODE_U_BOOT_SECTOR);
}

/* USB-download eMMC dumper: init MMC on configured MSC, read `count` 512B
 * sectors from `start` into `dst`. Returns sectors read (mmc_block_read). */


/* USB-download eMMC dumper: bring up MSC0 (ROM did NOT, since we entered via USB
 * download, not boot-from-eMMC), init MMC, read `count` 512B sectors from
 * `start` into `dst`. Returns sectors read. */

/* Fully-inlined, stage-gated USB-download eMMC dumper for bisecting the hang.
 * markers @0xb2401430 m[]: m0 stage, m1 probe, m2 caps, m4 block ret.
 * markers @0xb2401450 j[]: j0 sub-step, j1 CMD8 resp, j2 CMD1 OCR, j3 found ret.
 * stages: 1 clk,2 cdr,3 gpio,4 regprobe,5 (ret before udelay test),
 *   6 after udelay(0.5s), 7 mmc_init_host, 8 clk_switch, 9 sync_abort,
 *   10 CMD0, 11 CMD8, 12 CMD1(OCR), 13 mmc_found, 14 block_read. */
int spl_dump_emmc(unsigned int start, unsigned int count, unsigned int *dst,
		  unsigned int stage)
{
	volatile unsigned int *m = (volatile unsigned int *)0xb2401430;
	volatile unsigned int *j = (volatile unsigned int *)0xb2401450;
	uint32_t msc_cdr, to;
	int rr = -99, k;
	u8 *r;

	m[0]=0x5A000000; m[1]=0; m[2]=0; m[3]=0; m[4]=0;
	j[0]=0; j[1]=0; j[2]=0; j[3]=0; j[4]=0;

	/* --- stage=22: WDT-only, no card init. Used by pyread_tcm.py after
	 * draining TCM to re-enter download mode without doing anything else. --- */
	if (stage == 22) {
		m[4] = 0x5222DEAD;
		writel(0, 0xb240141c);
		writel((1 << 16), 0xb000203c);
		writel((1 << 1) | (3 << 3), 0xb000200c);
		writel(0, 0xb0002008);
		writel(10, 0xb0002000);
		writel(1, 0xb0002004);
		while (1) ;
	}

	/* --- GPIO snapshot: all ports A-F -> DRAM 0xa0010000 (readable over USB)
	 *     captured BEFORE we touch any pin, so eMMC CMD/DAT idle HIGH shows the bus --- */
	{
		volatile unsigned int *g = (volatile unsigned int *)0xa0010000;
		int _p;
		for (_p = 0; _p < 6; _p++) {
			unsigned int _b = 0xb0010000 + _p * 0x100;
			g[_p*8+0] = readl(_b + 0x00);  /* PIN  */
			g[_p*8+1] = readl(_b + 0x10);  /* INT  */
			g[_p*8+2] = readl(_b + 0x20);  /* MASK */
			g[_p*8+3] = readl(_b + 0x30);  /* PAT1 */
			g[_p*8+4] = readl(_b + 0x40);  /* PAT0 */
			g[_p*8+5] = readl(_b + 0x80);  /* PU   */
			g[_p*8+6] = readl(_b + 0x90);  /* PD   */
			g[_p*8+7] = 0x900D0000 | _p;
		}
	}
	if (stage < 1) return 0;

	writel(readl(CPM_BASE + CPM_CLKGR0) & ~CPM_CLKGR_MSC0, CPM_BASE + CPM_CLKGR0);
	m[0]=0x5A000001; if (stage < 2) return 0;

	msc_cdr = CONFIG_SYS_MPLL_FREQ / 50000000 / 2 - 1;
	writel(msc_cdr | CPM_MSCCDR_MPCS_MPLL | CPM_MSCCDR_CE, CPM_BASE + CPM_MSC0CDR);
	to = 2000;
	while ((readl(CPM_BASE + CPM_MSC0CDR) & CPM_MSCCDR_MSC_BUSY) && --to) ;
	m[0]=0x5A000002 | (to?0:0x80); if (stage < 3) return 0;

	/* MSC0 = PORT D, PD16-25, FUNCTION 0 (X2000). Was PA16-25 func1 = X1000 map = WRONG. */
	writel(0x03ff0000, GPIO_PXINTC(3));
	writel(0x03ff0000, GPIO_PXMASKC(3));
	writel(0x03ff0000, GPIO_PXPAT1C(3));
	writel(0x03ff0000, GPIO_PXPAT0C(3));   /* PAT0 CLEAR = function 0 */
	writel(0x03ff0000, GPIO_PXPDC(3));     /* clear pull-down on PD16-25 */
	writel(0x03ff0000, GPIO_PXPUS(3));     /* enable pull-up on CMD/DAT */
	{ volatile int _p; for (_p = 0; _p < 2000; _p++) ; }  /* let pulls settle */
	m[3] = readl(GPIO_PXPIN(3));           /* PD pad levels after mux+pull, pre-clock */
	m[0]=0x5A000003; if (stage < 4) return 0;

	io_base = MSC0_BASE;
	m[1]=0x5AAA0000;
	{ volatile unsigned int cap = readl(MSC0_BASE + 0x40);
	  volatile unsigned int ver = readl(MSC0_BASE + 0xfc) >> 16;
	  m[2]=cap; m[1]=0x5AAA0000 | (ver & 0xffff); }
	m[0]=0x5A000004; if (stage < 5) return 0;

	/* udelay sanity (CP0): ~0.5s if calibrated */
	for (k = 0; k < 20; k++) udelay(100);
	j[0]=0x4A000000;
	m[0]=0x5A000005; if (stage < 6) return 0;

	mmc_init_host();  j[0]=0x4A000001; if (stage < 7) return 0;
	msc_clk_switch(0);
	j[1] = msc_readw(MSC_CLK_CTRL_R);     /* b0 int_en b1 stable b2 sd_clk_en + divisor */
	j[2] = readl(CPM_BASE + CPM_MSC0CDR); /* MSC src clk cfg, BUSY=bit28 */
	j[3] = msc_readl(MSC_PSTATE_REG);     /* present state */
	{ int _d; for (_d = 0; _d < 40; _d++) mdelay(1); }  /* >74 init clocks + power settle */
	j[0]=0x4A000002; if (stage < 8) return 0;
	msc_sync_abort();  j[0]=0x4A000003; if (stage < 9) return 0;

	r = mmc_cmd(0, 0, 0, MSC_CMDAT_RESPONSE_NONE);  j[0]=0x4A000004; if (stage < 10) return 0;
	r = mmc_cmd(8, 0x1aa, 0, MSC_CMDAT_RESPONSE_R1);
	j[1]=0x48000000 | (r[1]<<8) | r[2];             j[0]=0x4A000005; if (stage < 11) return 0;
	m[4] = readl(GPIO_PXPIN(3));  /* PD pad levels with clock running, pre-CMD1 */
	/* RAW CMD1 capture: j1=NORMAL_INT_STAT j2=ERROR_INT_STAT j3=RESP01 j4=to-left */
	{
		u16 ns = 0, es = 0, ca;
		u32 to2 = 4000;
		msc_writew(MSC_NORMAL_INT_STAT_R, 0xffff);
		msc_writew(MSC_ERROR_INT_STAT_R, 0xffff);
		ca = package_cmd(1, 0, MSC_CMDAT_RESPONSE_R3);
		msc_writel(MSC_ARGUMENT_R, 0x403f8000);
		msc_writew(MSC_CMD_R, ca);
		do {
			ns = msc_readw(MSC_NORMAL_INT_STAT_R);
			es = msc_readw(MSC_ERROR_INT_STAT_R);
			if ((ns & MSC_CMD_COMPLETE_STAT_BIT) || es) break;
			udelay(10);
		} while (--to2);
		j[1] = ns; j[2] = es; j[3] = msc_readl(MSC_RESP01_R); j[4] = to2;
	}
	(void)r; j[0]=0x4A000006; if (stage < 12) return 0;

	/* --- stage=15 fast-write path: assumes card is already in TRAN state
	 * from a prior stage=13 launch in the same power-cycle. Skips CMD0..CMD7
	 * and the clock bump. Just does ONE CMD25 write from TCM.
	 */
	if (stage == 15 && readl(0xb240142c) == 0xA54E4B52) {
		u32 _start  = readl(0xb2401424);
		u32 _bpc    = readl(0xb2401428);
		u32 _src    = readl(0xb2401418);
		u32 _secbase = _start;                /* highcap assumed */
		u32 _arg     = _start;
		u32 _nob, _put = 0; int _derr = 0;
		u32 *_sp = _src ? (u32 *)_src : dst;
		u16 _ca15, _ns15 = 0, _es15 = 0; u32 _to15;
		highcap = 1;
		io_base = MSC0_BASE;   /* BSS cleared each launch; stage=13 sets this
		                        * but stage=15 skips that path. Without this,
		                        * msc_* I/O silently targets address 0. */
		/* Re-apply the MSC0 clock bump: pll_init() on each launch can reset
		 * MSC0CDR back to default, so we need to restore EXCLK div1 ~6MHz
		 * and re-enable internal + SD clocks before issuing any commands. */
		{ u16 _ck = MSC_INTERNAL_CLK_EN_BIT; u32 _t;
		  msc_writew(MSC_CLK_CTRL_R, 0);
		  writel(0xA0200001, 0xb0000068);
		  _t = 200000; while ((readl(0xb0000068) & (1 << 28)) && --_t) ;
		  { volatile u32 _d; for (_d = 0; _d < 100; _d++) ; }
		  msc_writew(MSC_CLK_CTRL_R, _ck);
		  _t = 200000; while (!(msc_readw(MSC_CLK_CTRL_R) & MSC_INTERNAL_CLK_STABLE_BIT) && --_t) ;
		  _ck |= MSC_SD_CLK_EN_BIT; msc_writew(MSC_CLK_CTRL_R, _ck);
		  { volatile u32 _d; for (_d = 0; _d < 200; _d++) ; } }
		m[0] = 0x5C000000;                    /* writer-fast marker */
		/* Poll CMD13 (SEND_STATUS) until the card is in TRAN (state=4) and
		 * READY_FOR_DATA. Each outer iter sends one CMD13; between iters a
		 * small volatile burn gives the card time to finish any internal
		 * programming from the previous CMD25. Up to ~6000 iters ~= several
		 * seconds budget before we give up and break out. */
		{ u32 _r13, _rcnt; int _ready = 0;
		  for (_rcnt = 0; _rcnt < 6000; _rcnt++) {
			msc_reset(MSC_SW_RST_CMD_BIT);
			msc_writew(MSC_NORMAL_INT_STAT_R, 0xffff); msc_writew(MSC_ERROR_INT_STAT_R, 0xffff);
			{ u16 _ca13 = package_cmd(13, 0, MSC_CMDAT_RESPONSE_R1);
			  msc_writel(MSC_ARGUMENT_R, 0x00010000);  /* RCA=0x0001 */
			  msc_writew(MSC_CMD_R, _ca13); }
			{ u32 _t = 200000; u16 _n, _e;
			  do { _n = msc_readw(MSC_NORMAL_INT_STAT_R); _e = msc_readw(MSC_ERROR_INT_STAT_R);
			       if ((_n & MSC_CMD_COMPLETE_STAT_BIT) || _e) break; } while (--_t);
			  if (!_t || _e) { j[4] = 0x5CFA1100 | (_e & 0xff); continue; } }
			_r13 = msc_readl(MSC_RESP01_R);
			/* R1 status bits: bit8 READY_FOR_DATA, bits[12:9]=CURRENT_STATE (4=TRAN) */
			if ((_r13 & 0x100) && (((_r13 >> 9) & 0xf) == 4)) { _ready = 1; break; }
			{ volatile u32 _d; for (_d = 0; _d < 2000; _d++) ; }
		  }
		  j[1] = _r13; j[2] = _rcnt;
		  if (!_ready) { m[4] = 0x5CBAD700; return 0; }
		}
		msc_reset(MSC_SW_RST_CMD_BIT); msc_reset(MSC_SW_RST_DAT_BIT);
		(void)msc_check_cmd_data_line(25);
		msc_writew(MSC_BLOCKSIZE_R, 0x200); msc_writew(MSC_BLOCKCOUNT_R, (u16)_bpc);
		msc_set_xfer_bus_width(bus_width);
		{ u16 xm = msc_readw(MSC_XFER_MODE_R);
		  xm &= ~MSC_DATA_XFER_DIR_BIT;
		  xm |= (MSC_BLOCK_COUNT_ENABLE_BIT | MSC_AUTO_CMD12_ENABLE | MSC_MULTI_BLK_SEL_BIT);
		  msc_writew(MSC_XFER_MODE_R, xm); }
		msc_writew(MSC_NORMAL_INT_STAT_R, 0xffff); msc_writew(MSC_ERROR_INT_STAT_R, 0xffff);
		_ca15 = package_cmd(25, 0, MSC_CMDAT_RESPONSE_R1) | MSC_DATA_PRESENT_SEL_BIT;
		msc_writel(MSC_ARGUMENT_R, _arg); msc_writew(MSC_CMD_R, _ca15);
		_to15 = 200000; do { _ns15 = msc_readw(MSC_NORMAL_INT_STAT_R); _es15 = msc_readw(MSC_ERROR_INT_STAT_R); if ((_ns15 & MSC_CMD_COMPLETE_STAT_BIT) || _es15) break; } while (--_to15);
		for (_nob = 0; _nob < _bpc && !_derr; _nob++) {
			u32 t2 = 2000000; int _c;
			while (!(msc_readw(MSC_NORMAL_INT_STAT_R) & MSC_BUF_WR_READY_STAT_BIT) && --t2) {
				if (msc_readw(MSC_ERROR_INT_STAT_R)) break;
			}
			_es15 = msc_readw(MSC_ERROR_INT_STAT_R);
			if (!t2 || _es15) { _derr = 1; break; }
			msc_writew(MSC_NORMAL_INT_STAT_R, MSC_BUF_WR_READY_STAT_BIT);
			for (_c = 0; _c < 128; _c++) msc_writel(MSC_BUF_DATA_R, *_sp++);
			_put++;
			if ((_nob & 0x1f) == 0) { m[0] = 0x5C000000 | _nob; m[3] = _put; }
		}
		{ u32 t3 = 2000000; while (!(msc_readw(MSC_NORMAL_INT_STAT_R) & MSC_XFER_COMPLETE_STAT_BIT) && --t3) ; }
		msc_reset(MSC_SW_RST_CMD_BIT); msc_reset(MSC_SW_RST_DAT_BIT);
		m[3] = _put;
		m[4] = 0x5C040000 | ((_put == _bpc && !_derr) ? 1 : 0);
		j[0] = _secbase; j[1] = _bpc; j[2] = _put;
		j[3] = ((u32)_es15 << 16) | _ns15;
		return 0;
	}

	/* buggy mmc_found removed; custom init+read below runs at stage>=12 */
	j[3]=0x4A030099;

		/* === EMMCREAD: full-image chunk reader. Init as EXCLK400 (24MHz EXCLK,400kHz)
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

					{ u32 _rt2; msc_writeb(MSC_SW_RST_R, MSC_SW_RST_CMD_BIT | MSC_SW_RST_DAT_BIT);
					  _rt2 = 200000; while ((msc_readb(MSC_SW_RST_R) & (MSC_SW_RST_CMD_BIT | MSC_SW_RST_DAT_BIT)) && --_rt2) ; }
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
			/* --- clock bump: EXCLK div1 ~6MHz (patch66 pattern) --- */
			{ u16 _ck = MSC_INTERNAL_CLK_EN_BIT; u32 _t;
			  msc_writew(MSC_CLK_CTRL_R, 0);
			  writel(0xA0200001, 0xb0000068);
			  _t = 200000; while ((readl(0xb0000068) & (1 << 28)) && --_t) ;
			  { volatile u32 _d; for (_d = 0; _d < 100; _d++) ; }
			  msc_writew(MSC_CLK_CTRL_R, _ck);
			  _t = 200000; while (!(msc_readw(MSC_CLK_CTRL_R) & MSC_INTERNAL_CLK_STABLE_BIT) && --_t) ;
			  _ck |= MSC_SD_CLK_EN_BIT; msc_writew(MSC_CLK_CTRL_R, _ck);
			  { volatile u32 _d; for (_d = 0; _d < 200; _d++) ; } }

			/* --- stage=20/21: CMD6 SWITCH to boot partition N, then read ---
			 * stage 20 => boot1, stage 21 => boot2.
			 * CMD6 arg = ACCESS[25:24] | INDEX[23:16] | VALUE[15:8] | CMD_SET[2:0]
			 *   ACCESS=3 (write byte), INDEX=179 (EXT_CSD[179] PARTITION_CONFIG),
			 *   VALUE[2:0]=partition access (1=boot1, 2=boot2, 0=user)
			 * After successful CMD6 the card is in prg state briefly, then returns
			 * to TRAN. We poll CMD13 until TRAN then fall through to the read below.
			 */
			if (stage == 20 || stage == 21) {
				u32 _p = (stage == 20) ? 1 : 2;
				u32 _arg6 = (3u << 24) | (179u << 16) | (_p << 8);
				/* Wait for DAT line idle before issuing CMD6 (no outstanding data xfer). */
				{ u32 _dt = 200000;
				  while ((msc_readl(MSC_PSTATE_REG) & MSC_CMD_INHIBIT_DAT_BIT) && --_dt) ; }
				msc_reset(MSC_SW_RST_CMD_BIT); msc_reset(MSC_SW_RST_DAT_BIT);
				msc_writew(MSC_NORMAL_INT_STAT_R, 0xffff); msc_writew(MSC_ERROR_INT_STAT_R, 0xffff);
				/* CMD6 SWITCH is R1b — card drives DAT0 low while busy. */
				_ca = package_cmd(6, 0, MSC_CMDAT_RESPONSE_R1b);
				msc_writel(MSC_ARGUMENT_R, _arg6); msc_writew(MSC_CMD_R, _ca);
				_to = 200000; do { _ns = msc_readw(MSC_NORMAL_INT_STAT_R); _es = msc_readw(MSC_ERROR_INT_STAT_R); if ((_ns & MSC_CMD_COMPLETE_STAT_BIT) || _es) break; } while (--_to);
				m[2] = 0x5CC60000 | ((u32)_es << 8) | (_ns & 0xff);
				/* Wait for busy to clear via CMD_INHIBIT_DAT (R1b). Bounded. */
				{ u32 _bt = 2000000;
				  while ((msc_readl(MSC_PSTATE_REG) & MSC_CMD_INHIBIT_DAT_BIT) && --_bt) ; }
				/* Also poll CMD13 for TRAN state + READY_FOR_DATA. */
				{ u32 _r13 = 0, _rc; int _ok = 0;
				  for (_rc = 0; _rc < 2000 && !_ok; _rc++) {
					msc_reset(MSC_SW_RST_CMD_BIT);
					msc_writew(MSC_NORMAL_INT_STAT_R, 0xffff); msc_writew(MSC_ERROR_INT_STAT_R, 0xffff);
					_ca = package_cmd(13, 0, MSC_CMDAT_RESPONSE_R1);
					msc_writel(MSC_ARGUMENT_R, 0x00010000);
					msc_writew(MSC_CMD_R, _ca);
					_to = 200000; do { _ns = msc_readw(MSC_NORMAL_INT_STAT_R); _es = msc_readw(MSC_ERROR_INT_STAT_R); if ((_ns & MSC_CMD_COMPLETE_STAT_BIT) || _es) break; } while (--_to);
					if (_to && !_es) {
						_r13 = msc_readl(MSC_RESP01_R);
						if ((_r13 & 0x100) && (((_r13 >> 9) & 0xf) == 4)) _ok = 1;
					}
					if (!_ok) { volatile u32 _d; for (_d = 0; _d < 2000; _d++) ; }
				  }
				  m[1] = _ok ? 0x5CC60001 : 0x5CC60000;
				  j[1] = _r13; j[2] = _rc;
				}
				/* Fall through to CMD18 read below — reads from the newly
				 * selected partition (boot1 or boot2). */
			}

			/* --- CMD25 multi-block WRITE path (stage==13) ---
			 * Gated on arm-magic 0xA54E4B52 at 0xb240142c to prevent accidental
			 * writes from stale ctl state. Source buf = dst = DRAM 0xa0000000.
			 * Host uploads payload to DRAM BEFORE launching this stage, then sets
			 * start LBA at 0xb2401424 and block count at 0xb2401428. */
			if (stage == 13 && readl(0xb240142c) == 0xA54E4B52) {
				u32 _start = readl(0xb2401424);
				u32 _bpc   = readl(0xb2401428);
				u32 _src   = readl(0xb2401418);   /* source address (TCM or DRAM) */
				u32 _secbase = highcap ? _start : (_start * 512);
				u32 _arg = highcap ? _start : (_start * 512);
				u32 _nob, _put = 0; int _derr = 0;
				/* Host put payload at _src: TCM before launch, or DRAM via a
				 * prior stage=1 launch that ran sdram_init. The ROM's USB
				 * mediator is NOT serviced during SPL execution, so we don't
				 * try to handshake here — the two-launch flow handles it. */
				u32 *_sp = _src ? (u32 *)_src : dst;
				u16 _last_ns = 0, _last_es = 0;
				/* j[2] / j[3] carry two words of the source buffer as sanity
				 * check — they should match what the host put there. */
				j[2] = _sp[0];
				j[3] = _sp[64];
				/* Mark write-path entry in m[0] (reader uses 0x5A0000NN pattern;
				 * writer uses 0x5B0000NN so a transcript can tell them apart.) */
				m[0] = 0x5B000000;
				msc_reset(MSC_SW_RST_CMD_BIT); msc_reset(MSC_SW_RST_DAT_BIT);
				(void)msc_check_cmd_data_line(25);
				msc_writew(MSC_BLOCKSIZE_R, 0x200); msc_writew(MSC_BLOCKCOUNT_R, (u16)_bpc);
				msc_set_xfer_bus_width(bus_width);
				/* XFER_MODE: enable block count, AUTO_CMD12, MULTI_BLK_SEL, and
				 * CLEAR DATA_XFER_DIR_BIT (write direction = 0). */
				{ u16 xm = msc_readw(MSC_XFER_MODE_R);
				  xm &= ~MSC_DATA_XFER_DIR_BIT;
				  xm |= (MSC_BLOCK_COUNT_ENABLE_BIT | MSC_AUTO_CMD12_ENABLE | MSC_MULTI_BLK_SEL_BIT);
				  msc_writew(MSC_XFER_MODE_R, xm); }
				msc_writew(MSC_NORMAL_INT_STAT_R, 0xffff); msc_writew(MSC_ERROR_INT_STAT_R, 0xffff);
				_ca = package_cmd(25, 0, MSC_CMDAT_RESPONSE_R1) | MSC_DATA_PRESENT_SEL_BIT;
				msc_writel(MSC_ARGUMENT_R, _arg); msc_writew(MSC_CMD_R, _ca);
				_to = 200000; do { _ns = msc_readw(MSC_NORMAL_INT_STAT_R); _es = msc_readw(MSC_ERROR_INT_STAT_R); if ((_ns & MSC_CMD_COMPLETE_STAT_BIT) || _es) break; } while (--_to);
				_last_ns = _ns; _last_es = _es;
				for (_nob = 0; _nob < _bpc && !_derr; _nob++) {
					u32 t2 = 2000000; int _c;
					while (!(msc_readw(MSC_NORMAL_INT_STAT_R) & MSC_BUF_WR_READY_STAT_BIT) && --t2) { if (msc_readw(MSC_ERROR_INT_STAT_R)) break; }
					_es = msc_readw(MSC_ERROR_INT_STAT_R);
					if (!t2 || _es) { _derr = 1; break; }
					msc_writew(MSC_NORMAL_INT_STAT_R, MSC_BUF_WR_READY_STAT_BIT);
					for (_c = 0; _c < 128; _c++) msc_writel(MSC_BUF_DATA_R, *_sp++);
					_put++;
					if ((_nob & 0x3f) == 0) { m[0] = 0x5B000000 | _nob; m[3] = _put; }
				}
				/* Wait for transfer-complete after the last block (card writes
				 * data through to the media; AUTO_CMD12 terminates the stream). */
				{ u32 t3 = 2000000; while (!(msc_readw(MSC_NORMAL_INT_STAT_R) & MSC_XFER_COMPLETE_STAT_BIT) && --t3) ; }
				msc_reset(MSC_SW_RST_CMD_BIT); msc_reset(MSC_SW_RST_DAT_BIT);
				/* Poll CMD13 until card returns to TRAN state (programming done).
				 * Without this, the NEXT launch's CMD0 can race the card's
				 * still-busy state and the init sequence hangs. */
				{ u32 _r13, _rc; int _tranok = 0;
				  for (_rc = 0; _rc < 3000; _rc++) {
					msc_reset(MSC_SW_RST_CMD_BIT);
					msc_writew(MSC_NORMAL_INT_STAT_R, 0xffff); msc_writew(MSC_ERROR_INT_STAT_R, 0xffff);
					{ u16 _c13 = package_cmd(13, 0, MSC_CMDAT_RESPONSE_R1);
					  msc_writel(MSC_ARGUMENT_R, 0x00010000);
					  msc_writew(MSC_CMD_R, _c13); }
					{ u32 _t = 200000; u16 _n13, _e13;
					  do { _n13 = msc_readw(MSC_NORMAL_INT_STAT_R); _e13 = msc_readw(MSC_ERROR_INT_STAT_R);
					       if ((_n13 & MSC_CMD_COMPLETE_STAT_BIT) || _e13) break; } while (--_t);
					  if (!_t || _e13) { { volatile u32 _d; for (_d = 0; _d < 5000; _d++) ; } continue; } }
					_r13 = msc_readl(MSC_RESP01_R);
					if ((_r13 & 0x100) && (((_r13 >> 9) & 0xf) == 4)) { _tranok = 1; break; }
					{ volatile u32 _d; for (_d = 0; _d < 2000; _d++) ; }
				  }
				  j[4] = (_tranok ? 0x5B050001 : 0x5B050000) | (_rc << 8); }
				m[3] = _put;
				m[4] = 0x5B040000 | ((_put == _bpc && !_derr) ? 1 : 0);
				j[0] = _secbase; j[1] = _bpc; j[2] = _put;
				j[3] = ((u32)_last_es << 16) | _last_ns;
				/* --- Auto-reset: if host set 0xb240141c = 0xDEAD0DE and the
				 * write succeeded, trigger a WDT reset so ROM re-enters USB
				 * download mode (BOOT pads must be left shorted). Host detects
				 * the re-enumeration and continues with the next chunk. No
				 * manual power-cycle needed. --- */
				if (readl(0xb240141c) == 0xDEAD0DE && _put == _bpc && !_derr) {
					m[4] = 0x5B04DEAD;                       /* mark reset-pending */
					writel(0, 0xb240141c);                   /* clear flag so stale
					                                          * state can't loop */
					writel((1 << 16), 0xb000203c);           /* TCU_TSCR: WDTSC — start WDT clock */
					writel((1 << 1) | (3 << 3), 0xb000200c); /* TCSR: RTC_EN + PRESCALE_64 */
					writel(0, 0xb0002008);                   /* TCNT = 0 */
					writel(10, 0xb0002000);                  /* TDR = 10 (~20ms at 32768/64 Hz) */
					writel(1, 0xb0002004);                   /* TCER = TCEN; WDT counts up */
					while (1) ;                              /* wait for reset */
				}
				goto _emmc_done;
			}

			/* --- patch66 pattern: msc_reset + check_cmd_data_line + ONE CMD18
			 * for the whole range with AUTO_CMD12 and MULTI_BLK_SEL.
			 *
			 * stage == 14: CHUNKED READ. Overrides dst to point at TCM
			 * (0xb2404000, 16 KiB payload area) and caps count to 32 blocks.
			 * After success, triggers WDT auto-reset if magic 0x0DEAD0DE is
			 * present at 0xb240141c — so the host can drive this unattended
			 * one chunk per power-cycle. --- */
			{
				u32 _start = readl(0xb2401424);
				u32 _bpc   = readl(0xb2401428);
				u32 _secbase = highcap ? _start : (_start * 512);
				u32 _arg = highcap ? _start : (_start * 512);
				u32 _nob, _got = 0; int _derr = 0;
				u32 *_dp = (stage == 14) ? (u32 *)0xb2404000 : dst;
				if (stage == 14 && _bpc > 32) _bpc = 32;
				u16 _last_ns = 0, _last_es = 0;
				msc_reset(MSC_SW_RST_CMD_BIT); msc_reset(MSC_SW_RST_DAT_BIT);
				(void)msc_check_cmd_data_line(18);
				msc_writew(MSC_BLOCKSIZE_R, 0x200); msc_writew(MSC_BLOCKCOUNT_R, (u16)_bpc);
				msc_set_xfer_bus_width(bus_width);
				{ u16 xm = msc_readw(MSC_XFER_MODE_R);
				  xm |= (MSC_BLOCK_COUNT_ENABLE_BIT | MSC_DATA_XFER_DIR_BIT | MSC_AUTO_CMD12_ENABLE | MSC_MULTI_BLK_SEL_BIT);
				  msc_writew(MSC_XFER_MODE_R, xm); }
				msc_writew(MSC_NORMAL_INT_STAT_R, 0xffff); msc_writew(MSC_ERROR_INT_STAT_R, 0xffff);
				_ca = package_cmd(18, 0, MSC_CMDAT_RESPONSE_R1) | MSC_DATA_PRESENT_SEL_BIT;
				msc_writel(MSC_ARGUMENT_R, _arg); msc_writew(MSC_CMD_R, _ca);
				_to = 200000; do { _ns = msc_readw(MSC_NORMAL_INT_STAT_R); _es = msc_readw(MSC_ERROR_INT_STAT_R); if ((_ns & MSC_CMD_COMPLETE_STAT_BIT) || _es) break; } while (--_to);
				_last_ns = _ns; _last_es = _es;
				for (_nob = 0; _nob < _bpc && !_derr; _nob++) {
					u32 t2 = 2000000; int _c;
					while (!(msc_readw(MSC_NORMAL_INT_STAT_R) & MSC_BUF_RD_READY_STAT_BIT) && --t2) { if (msc_readw(MSC_ERROR_INT_STAT_R)) break; }
					_es = msc_readw(MSC_ERROR_INT_STAT_R);
					if (!t2 || _es) { _derr = 1; break; }
					msc_writew(MSC_NORMAL_INT_STAT_R, MSC_BUF_RD_READY_STAT_BIT);
					for (_c = 0; _c < 128; _c++) *_dp++ = msc_readl(MSC_BUF_DATA_R);
					_got++;
					if ((_nob & 0x3f) == 0) { m[0] = 0x5A000000 | _nob; m[3] = _got; }
				}
				{ u32 t3 = 2000000; while (!(msc_readw(MSC_NORMAL_INT_STAT_R) & MSC_XFER_COMPLETE_STAT_BIT) && --t3) ; }
				msc_reset(MSC_SW_RST_CMD_BIT); msc_reset(MSC_SW_RST_DAT_BIT);
				m[3] = _got;
				m[4] = 0x5A040000 | ((_got == _bpc && !_derr) ? 1 : 0);
				j[0] = _secbase; j[1] = _bpc; j[2] = _got;
				j[3] = ((u32)_last_es << 16) | _last_ns;
				/* --- stage=14 auto-reset: if host armed 0xb240141c with
				 * 0x0DEAD0DE and the read succeeded, trigger WDT reset
				 * so ROM re-enters USB download mode and the host can
				 * continue with the next chunk. Mirrors the stage=13
				 * flasher's auto-reset. --- */
				if (stage == 14 && readl(0xb240141c) == 0xDEAD0DE &&
				    _got == _bpc && !_derr) {
					m[4] = 0x5A04DEAD;
					writel(0, 0xb240141c);
					writel((1 << 16), 0xb000203c);
					writel((1 << 1) | (3 << 3), 0xb000200c);
					writel(0, 0xb0002008);
					writel(10, 0xb0002000);
					writel(1, 0xb0002004);
					while (1) ;
				}
				goto _emmc_done;
			}
			if (0) { int _c;
				u32 _start = readl(0xb2401424);
				u32 _bpc   = readl(0xb2401428);
				u32 _secbase = highcap ? _start : (_start * 512);
				u32 _got = 0, _blk; int _derr = 0; u32 *_dp = dst;
				u16 _last_ns = 0, _last_es = 0;
				u32 _fail_stage = 0, _fail_blk = 0;
				(void)_secbase; (void)_dp; (void)_last_ns; (void)_last_es;
				if (_bpc > 31) _bpc = 31;  /* HARD CAP */
				for (_blk = 0; _blk < _bpc && !_derr; _blk++) {
					u32 _arg = highcap ? (_start + _blk) : ((_start + _blk) * 512);
					(void)_arg; (void)_c;
					{ u32 _lt = 200000; while ((msc_readl(MSC_PSTATE_REG) & (MSC_CMD_INHIBIT_BIT | MSC_CMD_INHIBIT_DAT_BIT)) && --_lt) ; }
					msc_writew(MSC_BLOCKSIZE_R, 0x200); msc_writew(MSC_BLOCKCOUNT_R, 1);
					msc_set_xfer_bus_width(bus_width);
					msc_writew(MSC_XFER_MODE_R, MSC_DATA_XFER_DIR_BIT);
					msc_writew(MSC_NORMAL_INT_STAT_R, 0xffff); msc_writew(MSC_ERROR_INT_STAT_R, 0xffff);
					_ca = package_cmd(17, 0, MSC_CMDAT_RESPONSE_R1) | MSC_DATA_PRESENT_SEL_BIT;
					msc_writel(MSC_ARGUMENT_R, _arg); msc_writew(MSC_CMD_R, _ca);
					_to = 80000; do { _ns = msc_readw(MSC_NORMAL_INT_STAT_R); _es = msc_readw(MSC_ERROR_INT_STAT_R); if ((_ns & MSC_CMD_COMPLETE_STAT_BIT) || _es) break; } while (--_to);
					_last_ns = _ns; _last_es = _es;
					if (!_to || _es) { _derr = 1; _fail_stage = 1; _fail_blk = _blk; break; }
					{ u32 t2 = 200000; while (!(msc_readw(MSC_NORMAL_INT_STAT_R) & MSC_BUF_RD_READY_STAT_BIT) && --t2) ;
					  if (!t2) { _derr = 1; _fail_stage = 2; _fail_blk = _blk; break; }
					  for (_c = 0; _c < 128; _c++) *_dp++ = msc_readl(MSC_BUF_DATA_R);
					  msc_writew(MSC_NORMAL_INT_STAT_R, MSC_BUF_RD_READY_STAT_BIT);
					}
					_got++;
					if ((_blk & 0x1f) == 0) { m[0] = 0x5A000000 | _blk; m[3] = _got; }
				}
				m[3] = _got;
				m[4] = 0x5A040000 | ((_got == _bpc && !_derr) ? 1 : 0);
				j[0] = _secbase; j[1] = _bpc; j[2] = _got;
				j[3] = ((u32)_last_es << 16) | _last_ns;
				j[4] = (_fail_stage << 24) | (_fail_blk & 0xffffff);
				goto _emmc_done;
			}
			if (0) {
				u32 _start = readl(0xb2401424);
				u32 _bpc   = readl(0xb2401428);
				u32 _secbase = highcap ? _start : (_start * 512);
				u32 _got = 0, _blk; int _derr = 0; u32 *_dp = dst;
				u16 _last_ns = 0, _last_es = 0;
				u32 _fail_stage = 0, _fail_blk = 0;
				(void)_secbase;
				for (_blk = 0; _blk < _bpc && !_derr; _blk++) {
					u32 _arg = highcap ? (_start + _blk) : ((_start + _blk) * 512);
					int _c;
					/* soft-reset CMD+DAT state between each block (clean controller state) */
					{ u32 _rt; msc_writeb(MSC_SW_RST_R, MSC_SW_RST_CMD_BIT | MSC_SW_RST_DAT_BIT);
					  _rt = 200000; while ((msc_readb(MSC_SW_RST_R) & (MSC_SW_RST_CMD_BIT | MSC_SW_RST_DAT_BIT)) && --_rt) ;
					  if (!_rt) { _derr = 1; _fail_stage = 5; _fail_blk = _blk; break; } }
					/* raw inhibit poll (no udelay) — bounded */
					{ u32 _lt = 200000; while ((msc_readl(MSC_PSTATE_REG) & (MSC_CMD_INHIBIT_BIT | MSC_CMD_INHIBIT_DAT_BIT)) && --_lt) ;
					  if (!_lt) { _derr = 1; _fail_stage = 4; _fail_blk = _blk; break; } }
					msc_writew(MSC_BLOCKSIZE_R, 0x200); msc_writew(MSC_BLOCKCOUNT_R, 1);
					msc_set_xfer_bus_width(bus_width);
					{ u16 xm = msc_readw(MSC_XFER_MODE_R);
					  xm &= ~(MSC_BLOCK_COUNT_ENABLE_BIT | MSC_AUTO_CMD12_ENABLE | MSC_MULTI_BLK_SEL_BIT);
					  xm |= MSC_DATA_XFER_DIR_BIT; msc_writew(MSC_XFER_MODE_R, xm); }
					msc_writew(MSC_NORMAL_INT_STAT_R, 0xffff); msc_writew(MSC_ERROR_INT_STAT_R, 0xffff);
					_ca = package_cmd(17, 0, MSC_CMDAT_RESPONSE_R1) | MSC_DATA_PRESENT_SEL_BIT;
					msc_writel(MSC_ARGUMENT_R, _arg); msc_writew(MSC_CMD_R, _ca);
					_to = 80000; do { _ns = msc_readw(MSC_NORMAL_INT_STAT_R); _es = msc_readw(MSC_ERROR_INT_STAT_R); if ((_ns & MSC_CMD_COMPLETE_STAT_BIT) || _es) break; } while (--_to);
					_last_ns = _ns; _last_es = _es;
					if (!_to || _es) { _derr = 1; _fail_stage = 1; _fail_blk = _blk; break; }
					{ u32 t2 = 200000; while (!(msc_readw(MSC_NORMAL_INT_STAT_R) & MSC_BUF_RD_READY_STAT_BIT) && --t2) ;
					  if (!t2) { _derr = 1; _fail_stage = 2; _fail_blk = _blk; break; }
					  for (_c = 0; _c < 128; _c++) *_dp++ = msc_readl(MSC_BUF_DATA_R);
					  msc_writew(MSC_NORMAL_INT_STAT_R, MSC_BUF_RD_READY_STAT_BIT);
					}
					/* no explicit XFER_COMPLETE wait (proven 10-block path skipped it;
					 * the next iter's inhibit poll gates DAT busy). */
					_got++;
					/* every 20 blocks, give card time to settle (empirical workaround
					 * for ~31-block CMD17 wedge). ~5000 volatile iters ≈ ~1ms. */
					if ((_blk & 0x13) == 0x13) {
						volatile u32 _dd; for (_dd = 0; _dd < 20000; _dd++) ;
					}
					if ((_blk & 0x3f) == 0) { m[0] = 0x5A000000 | _blk; m[3] = _got; } /* tick every 64 */
				}
				m[3] = _got;
				m[4] = 0x5A040000 | ((_got == _bpc && !_derr) ? 1 : 0);
				j[0] = _secbase; j[1] = _bpc; j[2] = _got;
				j[3] = ((u32)_last_es << 16) | _last_ns;
				j[4] = (_fail_stage << 24) | (_fail_blk & 0xffffff);
			}
		_emmc_done: ;
		} else {
			m[2] = 0x5ACC0000 | msc_readw(MSC_CLK_CTRL_R); m[4] = readl(MB + 0x24);
		}
	}
	(void)rr; (void)count;
	return 0;
}
