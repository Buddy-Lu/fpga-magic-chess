// search.sv - fixed-depth subtree searcher with its own stack.
// perft = 0: fail-hard alpha-beta, returns score / best root move / nodes.
// perft = 1: counts leaf positions at the given depth (move generator check).
// Moves are tried in the same order as sw/c/engine.c: from-square ascending,
// to-square ascending, promotions Q R B N. Two clocks per pseudo-legal move:
// GEN makes it, CHK rejects it if the mover's king is left attacked.
module search
  import chess_pkg::*;
#(
  parameter int MAXD = 8                 // deepest supported search
) (
  input  logic               clk,
  input  logic               rst,
  input  logic               start,      // pulse; ignored while busy
  input  logic               perft,
  input  logic [3:0]         depth,      // 1..MAXD
  input  logic signed [15:0] alpha_in,
  input  logic signed [15:0] beta_in,
  input  pos_t               pos_in,
  output logic               busy,
  output logic               done,       // set when finished, cleared by start
  output logic signed [15:0] score,
  output move_t              best,
  output logic [47:0]        nodes,      // legal moves made
  output logic [63:0]        leaves      // perft result
);
  typedef struct packed {
    pos_t               pos;
    bb_t                att;       // squares attacked by the opponent in pos
    bb_t                from_rem;  // own pieces not expanded yet
    bb_t                to_rem;    // targets of from_sq not tried yet
    logic [5:0]         from_sq;
    logic [1:0]         promo;     // 0..3 -> Q R B N
    logic signed [15:0] alpha;
    logic signed [15:0] beta;
    logic               legal;     // at least one legal move found
  } frame_t;

  typedef enum logic [2:0] { S_IDLE, S_INIT, S_GEN, S_CHK, S_EV1, S_EV2, S_RET, S_UPD } state_t;

  state_t state;
  frame_t cur, stk [MAXD];
  logic [3:0] ply, dleft;
  logic       perft_q;
  pos_t       child;
  move_t      root_mv;
  logic signed [15:0] val, retval, ev_score;

  // ---- combinational move generation on the current frame ----
  logic       us, promo, in_chk, illegal;
  bb_t        fbb, tbb, tg, pawns;
  logic [5:0] tsq;
  move_t      mv;
  pos_t       mk;
  frame_t     push;

  always_comb begin
    us     = cur.pos.side;
    fbb    = cur.from_rem & (~cur.from_rem + 64'd1);  // lowest set bit
    tbb    = cur.to_rem & (~cur.to_rem + 64'd1);
    tsq    = lsb(cur.to_rem);
    pawns  = piece(cur.pos, us, P);
    promo  = pawns[cur.from_sq] && (tsq[5:3] == 3'd7 || tsq[5:3] == 3'd0);
    mv     = '{promo: promo ? 3'd4 - {1'b0, cur.promo} : 3'd0, to: tsq, from: cur.from_sq};
    tg     = targets(cur.pos, fbb, cur.att);
    mk     = make(cur.pos, mv);
    in_chk = |(cur.att & piece(cur.pos, us, K));
    // child.side is the opponent of the mover; the mover's king must not be attacked.
    illegal = |(attacks_by(child, child.side) & piece(child, ~child.side, K));
    push       = cur;
    push.legal = 1'b1;
  end

  eval u_eval (.clk(clk), .pos(child), .score(ev_score));

  assign busy = state != S_IDLE;

  always_ff @(posedge clk) begin
    if (rst) begin
      state <= S_IDLE;
      done  <= 1'b0;
    end else begin
      case (state)
        S_IDLE: if (start) begin
          cur.pos   <= pos_in;
          cur.alpha <= alpha_in;
          cur.beta  <= beta_in;
          perft_q   <= perft;
          dleft     <= depth;
          ply       <= '0;
          nodes     <= '0;
          leaves    <= '0;
          best      <= '0;
          done      <= 1'b0;
          state     <= S_INIT;
        end

        S_INIT: begin  // entering a node
          cur.att      <= attacks_by(cur.pos, ~us);
          cur.from_rem <= occ_of(cur.pos, us);
          cur.to_rem   <= '0;
          cur.promo    <= '0;
          cur.legal    <= 1'b0;
          state        <= S_GEN;
        end

        S_GEN: begin
          if (cur.to_rem != 0) begin  // make the next move of the current piece
            child <= mk;
            if (ply == 0) root_mv <= mv;
            if (promo && cur.promo != 2'd3) cur.promo <= cur.promo + 2'd1;
            else begin
              cur.promo  <= '0;
              cur.to_rem <= cur.to_rem & ~tbb;
            end
            state <= S_CHK;
          end else if (cur.from_rem != 0) begin  // next piece
            cur.from_sq  <= lsb(cur.from_rem);
            cur.to_rem   <= tg;
            cur.from_rem <= cur.from_rem & ~fbb;
          end else begin  // node exhausted
            retval <= cur.legal ? cur.alpha : (in_chk ? -MATE + 16'(ply) : 16'sd0);
            state  <= S_RET;
          end
        end

        S_CHK: begin
          if (illegal) state <= S_GEN;
          else begin
            cur.legal <= 1'b1;
            nodes     <= nodes + 48'd1;
            if (dleft == 4'd1) begin  // child is a leaf
              if (perft_q) begin
                leaves <= leaves + 64'd1;
                state  <= S_GEN;
              end else state <= S_EV1;
            end else begin  // push and descend
              stk[ply[2:0]] <= push;
              cur.pos   <= child;
              cur.alpha <= -$signed(cur.beta);
              cur.beta  <= -$signed(cur.alpha);
              ply       <= ply + 4'd1;
              dleft     <= dleft - 4'd1;
              state     <= S_INIT;
            end
          end
        end

        S_EV1: state <= S_EV2;  // wait for the evaluator pipeline
        S_EV2: begin
          val   <= -ev_score;
          state <= S_UPD;
        end

        S_RET: begin  // leave a node
          if (ply == 0) begin
            score <= retval;
            done  <= 1'b1;
            state <= S_IDLE;
          end else begin
            cur   <= stk[ply[2:0] - 3'd1];
            ply   <= ply - 4'd1;
            dleft <= dleft + 4'd1;
            val   <= -retval;
            state <= perft_q ? S_GEN : S_UPD;
          end
        end

        S_UPD: begin  // val = score of the move just searched, for the side to move in cur
          state <= S_GEN;
          if (val > $signed(cur.alpha)) begin
            cur.alpha <= val;
            if (ply == 0) best <= root_mv;
            if (val >= $signed(cur.beta)) begin  // cutoff
              retval <= val;
              state  <= S_RET;
            end
          end
        end

        default: state <= S_IDLE;
      endcase
    end
  end
endmodule
