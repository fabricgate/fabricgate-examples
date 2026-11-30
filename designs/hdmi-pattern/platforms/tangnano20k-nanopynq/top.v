// Tang Nano 20K example for `nanopynq build`, the 9K one on the 20K's pins: the base design (UART link through
// the BL616, sysinfo, LEDs, buttons) plus video @0x6000 (nanopynq's hdmi_testpat: 640x480@60 colour bars or a
// solid colour, frame counter) on the board's HDMI connector. Clocks: rPLL 27 -> 126 MHz (x14/3 as in Apicula's
// DVI example, VCO 1008 MHz), CLKDIV /5 -> 25.2 MHz pixel clock. Each TMDS lane is an OSER10 (10:1, DDR on the
// 126 MHz FCLK = 252 Mbit/s) into true LVDS (TLVDS_OBUF, LVDS25), as Sipeed's and Apicula's 20K HDMI examples
// drive these pins. The clock lane sends 0000011111 once per pixel. All 6 LEDs are the leds GPIO. LEDs are
// active-low, buttons active-high.
module top #(
    parameter [31:0] DESIGN_ID = 32'd0  // sysinfo design_id, set by nanopynq build
) (
    input        clk,       // 27 MHz
    input        uart_rx,
    output       uart_tx,
    output [5:0] led,
    input  [1:0] btn,
    output       tmds_clk_p,
    output       tmds_clk_n,
    output [2:0] tmds_d_p,
    output [2:0] tmds_d_n
);
    // Power-on reset: no reset pin, hold rst for 16 clocks after configuration.
    reg [4:0] por = 5'd0;
    wire      rst = !por[4];
    always @(posedge clk) if (rst) por <= por + 1'b1;

    wire [29:0] adr;
    wire [31:0] dat_w, dat_r;
    wire        we, stb, ack;
    uartbone_bridge #(.CLK_HZ(27_000_000), .BAUD(115200)) bridge (
        .clk(clk), .rst(rst), .uart_rx(uart_rx), .uart_tx(uart_tx),
        .bus_adr(adr), .bus_dat_w(dat_w), .bus_dat_r(dat_r), .bus_we(we), .bus_stb(stb), .bus_ack(ack));

    // video sits on base_regs' external port: it reads 0 outside its window and acks every strobe.
    wire [31:0] vid_dat;
    wire        vid_ack, vid_hit;
    wire [5:0]  leds;
    base_regs #(.LED_WIDTH(6), .BTN_WIDTH(2), .DESIGN_ID(DESIGN_ID)) regs (
        .clk(clk), .rst(rst), .bus_adr(adr), .bus_dat_w(dat_w), .bus_we(we), .bus_stb(stb),
        .bus_dat_r(dat_r), .bus_ack(ack), .leds(leds), .buttons(btn),
        .ext_hit(vid_hit), .ext_dat_r(vid_dat), .ext_ack(vid_ack));

    wire fclk, pclk, lock;
    rPLL #(
        .FCLKIN("27"), .DEVICE("GW2AR-18C"),
        // 27 / 3 * 14 = 126 MHz. VCO 126 * 8 = 1008 MHz, mid-range for GW2A (500-1250 MHz); the 9K's 504 MHz
        // would sit 1 % above this family's minimum.
        .IDIV_SEL(2), .FBDIV_SEL(13), .ODIV_SEL(8),
        .DYN_IDIV_SEL("false"), .DYN_FBDIV_SEL("false"), .DYN_ODIV_SEL("false"), .DYN_DA_EN("true"),
        .PSDA_SEL("0000"), .DUTYDA_SEL("1000"), .CLKOUT_FT_DIR(1'b1), .CLKOUTP_FT_DIR(1'b1),
        .CLKOUT_DLY_STEP(0), .CLKOUTP_DLY_STEP(0), .CLKFB_SEL("internal"),
        .CLKOUT_BYPASS("false"), .CLKOUTP_BYPASS("false"), .CLKOUTD_BYPASS("false"),
        .DYN_SDIV_SEL(2), .CLKOUTD_SRC("CLKOUT"), .CLKOUTD3_SRC("CLKOUT")
    ) pll (
        .CLKIN(clk), .CLKFB(1'b0), .RESET(1'b0), .RESET_P(1'b0), .FBDSEL(6'b0), .IDSEL(6'b0), .ODSEL(6'b0),
        .PSDA(4'b0), .DUTYDA(4'b0), .FDLY(4'b0),
        .CLKOUT(fclk), .CLKOUTP(), .CLKOUTD(), .CLKOUTD3(), .LOCK(lock));
    CLKDIV #(.DIV_MODE("5"), .GSREN("false")) div5 (
        .HCLKIN(fclk), .RESETN(lock), .CALIB(1'b0), .CLKOUT(pclk));

    reg [2:0] prst_s = 3'b111;  // pixel-domain reset until the PLL has locked
    always @(posedge pclk or negedge lock)
        if (!lock) prst_s <= 3'b111;
        else prst_s <= {prst_s[1:0], 1'b0};
    wire prst = prst_s[2];

    wire [9:0] w0, w1, w2;
    hdmi_testpat #(.BASE(32'h0000_6000)) video (
        .clk(clk), .rst(rst), .bus_adr(adr), .bus_dat_w(dat_w), .bus_we(we), .bus_stb(stb),
        .bus_dat_r(vid_dat), .bus_ack(vid_ack), .hit(vid_hit),
        .pclk(pclk), .prst(prst), .tmds0(w0), .tmds1(w1), .tmds2(w2));

    wire [39:0] words = {10'b0000011111, w2, w1, w0};  // {clock, red, green, blue}
    wire [3:0]  ser;
    genvar i;
    generate for (i = 0; i < 4; i = i + 1) begin : lane
        OSER10 #(.GSREN("false"), .LSREN("true")) oser (
            .D0(words[i*10+0]), .D1(words[i*10+1]), .D2(words[i*10+2]), .D3(words[i*10+3]),
            .D4(words[i*10+4]), .D5(words[i*10+5]), .D6(words[i*10+6]), .D7(words[i*10+7]),
            .D8(words[i*10+8]), .D9(words[i*10+9]), .PCLK(pclk), .FCLK(fclk), .RESET(prst), .Q(ser[i]));
    end endgenerate
    TLVDS_OBUF b0 (.I(ser[0]), .O(tmds_d_p[0]), .OB(tmds_d_n[0]));
    TLVDS_OBUF b1 (.I(ser[1]), .O(tmds_d_p[1]), .OB(tmds_d_n[1]));
    TLVDS_OBUF b2 (.I(ser[2]), .O(tmds_d_p[2]), .OB(tmds_d_n[2]));
    TLVDS_OBUF bc (.I(ser[3]), .O(tmds_clk_p),  .OB(tmds_clk_n));

    assign led = ~leds;
endmodule
