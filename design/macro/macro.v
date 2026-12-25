// Behavioural model of the 256 x 32 1RW synchronous SRAM macro.
//
// NO TIMING. There are no delays, specify blocks or setup/hold checks, and Q
// changes at the rising clock edge. This file is not timing evidence: it says
// nothing about access time, minimum clock pulse or write completion.
//
// Hand-written from design/macro/README.md ("Protocol") and
// design/macro/macro.spice; it is not extracted or generated from them.
// Pins match macro.spice and layout/sram_256x32/macro.lef
// (design/macro/check_verilog_pins.py).
//
//   rising CLK, CEN=1            disabled: Q and contents hold
//   rising CLK, CEN=0, write     mem[A] <= D, Q holds
//   rising CLK, CEN=0, read      Q <= mem[A]
//
// A, CEN, GWEN, WEN and D are taken at the rising edge. All enables are
// active low.
//
// WMASK_W is the width of WEN and selects the decode:
//   1   (netlist on main)  write only when GWEN=0 and WEN=0; else read.
//   32  (proposed in PR #130, not on main)  GWEN=0 is a write cycle and
//       WEN[i]=0 writes bit i; GWEN=1 is a read.
// No other value is supported.
//
// Behaviour neither the spec nor the netlist settles, and what this model does,
// is listed in design/macro/README.md ("Verilog model").

`timescale 1ns / 1ps

module macro #(
    parameter WMASK_W = 1
) (
    input  wire [7:0]         A,
    input  wire               CEN,
    input  wire               CLK,
    input  wire [31:0]        D,
    output reg  [31:0]        Q,
    input  wire               GWEN,
    input  wire [WMASK_W-1:0] WEN,
    inout  wire               VDD,
    inout  wire               VSS
);

    reg [31:0] mem [0:255];

    reg     rsel;   // 0 = write, 1 = read, x = unknown
    reg     mask;   // per-bit mask, 0 = write this bit
    reg     bit_in;
    integer i, w;

    initial begin
        if (WMASK_W != 1 && WMASK_W != 32)
            $fatal(1, "macro: WMASK_W must be 1 or 32");
    end

    // A transition to X is not a clock edge; only one that ends at 1 is.
    always @(posedge CLK) if (CLK === 1'b1 && CEN !== 1'b1) begin
        rsel = (WMASK_W == 1) ? (GWEN | WEN[0]) : GWEN;

        if (rsel !== 1'b1) begin
            for (i = 0; i < 32; i = i + 1) begin
                mask = (WMASK_W == 1) ? 1'b0 : WEN[i];
                if (mask !== 1'b1) begin
                    // Stored data is D only if the write is certain.
                    bit_in = (CEN === 1'b0 && rsel === 1'b0 && mask === 1'b0)
                             ? (D[i] ^ 1'b0) : 1'bx;
                    if (^A === 1'bx) begin
                        // Any word may have been hit.
                        for (w = 0; w < 256; w = w + 1)
                            mem[w][i] = 1'bx;
                    end else begin
                        mem[A][i] = bit_in;
                    end
                end
            end
        end

        if (rsel !== 1'b0) begin
            if (CEN === 1'b0 && rsel === 1'b1 && ^A !== 1'bx)
                Q <= mem[A];
            else
                Q <= 32'bx;
        end
    end

endmodule
