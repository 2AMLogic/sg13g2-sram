// Self-checking bench for macro.v. Run by test_verilog.py.
//
// The reference model below shares no code with the macro: it keeps each word
// as a (value, known) pair of two-state vectors and decides the cycle type from
// a truth table. Q is compared after every rising edge and again after the
// inputs have been scrambled in each clock phase, and any Q change away from a
// rising edge fails.

`timescale 1ns / 1ps

module macro_tb;
    parameter WMASK_W = 1;

    localparam NOP = 0, WRITE = 1, READ = 2, MAYBE = 3;

    reg  [7:0]         A;
    reg                CEN, CLK, GWEN;
    reg  [31:0]        D;
    reg  [WMASK_W-1:0] WEN;
    wire [31:0]        Q;
    wire               VDD = 1'b1;
    wire               VSS = 1'b0;

    macro #(.WMASK_W(WMASK_W)) dut (
        .A(A), .CEN(CEN), .CLK(CLK), .D(D), .Q(Q),
        .GWEN(GWEN), .WEN(WEN), .VDD(VDD), .VSS(VSS)
    );

    reg [31:0] ref_val [0:255];
    reg [31:0] ref_kn  [0:255];
    reg [31:0] q_val, q_kn;

    integer checks = 0;
    integer cycles = 0;
    integer seed = 389;
    time    last_rise = 0;

    always @(posedge CLK) last_rise = $time;

    always @(Q)
        if ($time != 0 && $time != last_rise)
            fail("Q changed away from a rising clock edge");

    task fail(input [8*64-1:0] why);
        begin
            $display("FAIL: %0s (cycle %0d: CEN=%b GWEN=%b WEN=%h A=%h D=%h Q=%h)",
                     why, cycles, CEN, GWEN, WEN, A, D, Q);
            $finish_and_return(1);
        end
    endtask

    task check_q(input [8*64-1:0] why);
        integer b;
        begin
            checks = checks + 1;
            for (b = 0; b < 32; b = b + 1) begin
                if (q_kn[b]) begin
                    if (Q[b] !== q_val[b]) fail(why);
                end else begin
                    if (Q[b] !== 1'bx) fail(why);
                end
            end
        end
    endtask

    // Cycle type from the enables, as on main (WMASK_W=1) or PR #130 (32).
    function integer decode(input cen, input gwen, input wen0);
        begin
            if (cen === 1'b1) begin
                decode = NOP;
            end else if (WMASK_W == 1) begin
                case ({gwen, wen0})
                    2'b00:                      decode = WRITE;
                    2'b01, 2'b10, 2'b11,
                    2'b1x, 2'bx1, 2'b1z, 2'bz1: decode = READ;
                    default:                    decode = MAYBE;
                endcase
            end else begin
                case (gwen)
                    1'b0:    decode = WRITE;
                    1'b1:    decode = READ;
                    default: decode = MAYBE;
                endcase
            end
        end
    endfunction

    task ref_cycle;
        integer kind, b, w;
        reg     a_ok, sure, selected, maybe_selected, value_known;
        begin
            kind = decode(CEN, GWEN, WEN[0]);
            a_ok = (^A !== 1'bx);
            sure = (CEN === 1'b0);
            if (kind == WRITE || kind == MAYBE) begin
                for (b = 0; b < 32; b = b + 1) begin
                    selected       = (WMASK_W == 1) || (WEN[b % WMASK_W] === 1'b0);
                    maybe_selected = (WMASK_W == 1) || (WEN[b % WMASK_W] !== 1'b1);
                    value_known    = sure && kind == WRITE && selected
                                     && (D[b] === 1'b0 || D[b] === 1'b1);
                    if (maybe_selected) begin
                        if (!a_ok) begin
                            for (w = 0; w < 256; w = w + 1) ref_kn[w][b] = 1'b0;
                        end else begin
                            ref_kn[A][b]  = value_known;
                            ref_val[A][b] = (D[b] === 1'b1);
                        end
                    end
                end
            end
            if (kind == READ && sure && a_ok) begin
                q_kn  = ref_kn[A];
                q_val = ref_val[A];
            end else if (kind == READ || kind == MAYBE) begin
                q_kn = 32'b0;
            end
        end
    endtask

    // Inputs that must be ignored until the next rising edge.
    task scramble;
        begin
            A    = $random(seed);
            D    = $random(seed);
            WEN  = $random(seed);
            GWEN = $random(seed);
            CEN  = $random(seed);
        end
    endtask

    task cycle(input cen, input gwen, input [WMASK_W-1:0] wen,
               input [7:0] a, input [31:0] d);
        begin
            scramble;
            #1 check_q("Q did not hold in the low phase");
            CEN = cen; GWEN = gwen; WEN = wen; A = a; D = d;
            #1;
            ref_cycle;
            cycles = cycles + 1;
            CLK = 1'b1;
            #1 check_q("Q wrong after the rising edge");
            scramble;
            #1 check_q("Q did not hold in the high phase");
            CLK = 1'b0;
            #1 check_q("Q did not hold after the falling edge");
        end
    endtask

    localparam [WMASK_W-1:0] ALL = {WMASK_W{1'b0}};   // write every bit
    localparam [WMASK_W-1:0] OFF = {WMASK_W{1'b1}};   // write no bit

    task wr(input [7:0] a, input [31:0] d);
        cycle(1'b0, 1'b0, ALL, a, d);
    endtask

    task rd(input [7:0] a);
        cycle(1'b0, 1'b1, OFF, a, $random(seed));
    endtask

    function [31:0] pat(input [7:0] a);
        pat = {a, ~a, a ^ 8'h5a, a + 8'd1};
    endfunction

    task read_all;
        integer n;
        for (n = 0; n < 256; n = n + 1) rd(n);
    endtask

    integer n, g, w;

    initial begin
        CLK = 1'b0;
        q_kn = 32'b0;
        q_val = 32'b0;
        for (n = 0; n < 256; n = n + 1) begin
            ref_kn[n] = 32'b0;
            ref_val[n] = 32'b0;
        end

        // Contents and Q are unknown until written.
        read_all;

        // Every address, then read all back.
        for (n = 0; n < 256; n = n + 1) wr(n, pat(n));
        read_all;

        // Back-to-back write then read of the same address, and write after
        // read, at every address.
        for (n = 0; n < 256; n = n + 1) begin
            wr(n, ~pat(n));
            rd(n);
        end
        for (n = 255; n >= 0; n = n - 1) begin
            rd(n);
            wr(n, pat(n));
        end
        read_all;

        // Q holds across write cycles.
        rd(8'h11);
        for (n = 0; n < 16; n = n + 1) wr(8'h80 + n, $random(seed));
        wr(8'h11, 32'h0);

        // All four GWEN/WEN combinations at every address, with Q first set
        // from another word so that a read and a hold differ.
        for (n = 0; n < 256; n = n + 1) begin
            for (g = 0; g < 2; g = g + 1) begin
                for (w = 0; w < 2; w = w + 1) begin
                    wr(n, pat(n));
                    rd(n ^ 8'h01);
                    cycle(1'b0, g[0], {WMASK_W{w[0]}}, n, ~pat(n));
                    rd(n);
                end
            end
        end

        // Disabled cycles: every enable combination leaves Q and contents.
        for (n = 0; n < 256; n = n + 1) wr(n, pat(n));
        rd(8'h42);
        for (n = 0; n < 256; n = n + 1)
            cycle(1'b1, n[0], {WMASK_W{n[1]}}, n, ~pat(n));
        read_all;

        // Mixed masks (single-bit and random); with WMASK_W=1 only bit 0 of
        // the random value is used.
        for (n = 0; n < 32; n = n + 1) begin
            cycle(1'b0, 1'b0, ~({{(WMASK_W-1){1'b0}}, 1'b1} << (n % WMASK_W)),
                  n, $random(seed));
            rd(n);
        end

        // Random traffic over a small address window.
        for (n = 0; n < 5000; n = n + 1)
            cycle(($random(seed) & 7) == 0, $random(seed), $random(seed),
                  $random(seed) & 8'h0f, $random(seed));
        read_all;

        // Unknowns. Each case starts from known contents.
        for (n = 0; n < 256; n = n + 1) wr(n, pat(n));
        wr(8'h01, 32'bx);                                   // unknown data
        rd(8'h01);
        wr(8'h02, 32'hzzzz_0000);
        rd(8'h02);
        rd(8'bx000_0000);                                   // read, unknown A
        rd(8'h03);
        cycle(1'bx, 1'b1, OFF, 8'h04, 32'h0);               // CEN?, read
        rd(8'h04);
        cycle(1'bx, 1'b0, ALL, 8'h05, 32'h0);               // CEN?, write
        rd(8'h05);
        cycle(1'b0, 1'bx, ALL, 8'h06, 32'h0);               // GWEN?
        rd(8'h06);
        cycle(1'b0, 1'b0, {WMASK_W{1'bx}}, 8'h07, 32'h0);   // WEN?
        rd(8'h07);
        cycle(1'b0, 1'b1, {WMASK_W{1'bx}}, 8'h08, 32'h0);   // read for certain
        cycle(1'b0, 1'bx, OFF, 8'h09, 32'h0);
        rd(8'h09);
        cycle(1'b1, 1'bx, {WMASK_W{1'bx}}, 8'bx, 32'bx);    // disabled
        read_all;
        cycle(1'b0, 1'b0, ALL, 8'b0000_000x, 32'h0);        // write, unknown A
        read_all;

        // A clock going to X is not an edge.
        wr(8'h20, pat(8'h20));
        rd(8'h20);
        CEN = 1'b0; GWEN = 1'b0; WEN = ALL; A = 8'h20; D = 32'h0;
        #1 CLK = 1'bx;
        #1 check_q("Q changed on a clock going to X");
        CLK = 1'b0;
        #1;
        rd(8'h20);

        $display("PASS: %0d cycles, %0d checks, WMASK_W=%0d", cycles, checks, WMASK_W);
        $finish;
    end
endmodule
