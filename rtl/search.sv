// search.sv - subtree searcher with its own stack, bit-exact with ab()/qs() in sw/c/engine.c.
// perft = 0: fail-hard alpha-beta + quiescence search, returns score / best root move / nodes.
// perft = 1: counts leaf positions at the given depth (move generator check).
//
// Move order per node: TT move, captures (victim Q R B N P, victim squares ascending,
// attackers P N B R Q K ascending, promotions Q R B N), killer, quiet moves (from-square
// ascending, to-square ascending). Moves are produced one at a time from bitboards; a
// move tried in an earlier phase is skipped later. GEN makes a move, CHK rejects it if
// the mover's king is left attacked, then the child is pushed and searched.
// Feature switches match the C Cfg so that every stage can be checked against C.
module search
  import chess_pkg::*;
  import zob_pkg::*;
#(
  parameter int MAXP    = 32,  // stack frames (main search + quiescence)
  parameter int TT_BITS = 15,  // 2^TT_BITS transposition table entries in block RAM
  parameter bit USE_TT  = 1,
  parameter bit USE_KILLER = 1,
  parameter bit USE_NMP = 1,
  parameter bit USE_LMR = 1,
  parameter bit USE_EVAL2 = 1
) (
  input  logic               clk,
  input  logic               rst,
  input  logic               start,      // pulse; ignored while busy
  input  logic               clear,      // pulse: clear the TT (busy for 2^TT_BITS clocks)
  input  logic               abort,      // stop the running search; done and aborted are set
  input  logic               perft,
  input  logic [3:0]         depth,      // 1..15
  input  logic signed [15:0] alpha_in,
  input  logic signed [15:0] beta_in,
  input  pos_t               pos_in,
  input  logic [63:0]        hash_in,    // Zobrist hash of pos_in (computed by the PS)
  output logic               busy,
  output logic               done,       // set when finished, cleared by start
  output logic               aborted,
  output logic signed [15:0] score,
  output move_t              best,
  output logic [47:0]        nodes,      // legal moves made
  output logic [63:0]        leaves      // perft result
);
  localparam logic [2:0] PH_TT = 0, PH_CAP = 1, PH_KILL = 2, PH_QUIET = 3, PH_END = 4;
  localparam logic [1:0] T_EXACT = 1, T_LOWER = 2, T_UPPER = 3;

  typedef struct packed {
    pos_t               pos;
    logic [63:0]        hash;
    bb_t                att;       // squares attacked by the opponent
    bb_t                vleft;     // victim squares not expanded yet
    bb_t                arem;      // attackers of vsq not tried yet
    bb_t                from_rem;  // own pieces not expanded yet (quiet phase)
    bb_t                to_rem;    // quiet targets of from_sq not tried yet
    logic [5:0]         vsq;
    logic [5:0]         from_sq;
    logic [1:0]         promo;     // 0..3 -> Q R B N
    logic [2:0]         phase;
    logic [3:0]         depth;     // 0 = quiescence node
    logic signed [15:0] alpha;
    logic signed [15:0] beta;
    logic signed [15:0] alpha0;    // alpha on entry, for the TT bound
    logic               legal;     // at least one legal move found
    logic               nullok;    // null move allowed (parent move was not null)
    logic               innull;    // the child being searched is the null move
    logic               redu;      // the child being searched is reduced (LMR)
    logic [1:0]         quiets;    // quiet moves searched, saturating at 3
    move_t              ttm, km, bm, mv;  // TT move, killer tried, best, move being searched
    logic [2:0]         mvph;      // phase mv came from
  } frame_t;

  typedef enum logic [3:0] {
    S_IDLE, S_CLR, S_INIT, S_PROBE, S_NULL, S_QE1, S_QE2, S_GEN, S_CHK, S_RET, S_UPD
  } state_t;

  state_t state;
  frame_t cur, push, stk_top;
  logic   stk_we;
  logic [4:0] ply;
  logic       perft_q, nostore;
  pos_t       child;
  logic [63:0] chash;
  logic signed [15:0] val, retval, ev_score;
  move_t      kill [MAXP];
  logic [MAXP-1:0] kvalid;

  // ---- transposition table: {check[31:0], move, score, depth, flag} ----
  localparam int TW = 32 + 15 + 16 + 4 + 2;
  logic [TW-1:0] tt_mem [2**TT_BITS];
  logic [TW-1:0] tt_q, tt_wd, tt_wd_q;
  logic [TT_BITS-1:0] tt_wa, clr_a;
  logic tt_we;
  // Writes are registered: S_RET / S_CLR set tt_we, tt_wa, tt_wd_q; the RAM writes one edge later.
  always_ff @(posedge clk) begin
    if (tt_we) tt_mem[tt_wa] <= tt_wd_q;
    tt_q <= tt_mem[cur.hash[TT_BITS-1:0]];
    tt_wd_q <= (state == S_CLR) ? '0 : tt_wd;
  end
  wire [31:0]        tt_check = tt_q[TW-1 -: 32];
  wire move_t        tt_move  = tt_q[TW-33 -: 15];
  wire signed [15:0] tt_score = tt_q[TW-48 -: 16];
  wire [3:0]         tt_depth = tt_q[5:2];
  wire [1:0]         tt_flag  = tt_q[1:0];
  wire               tt_hit   = USE_TT && tt_flag != 0 && tt_check == cur.hash[63:32];

  // ---- frame stack: one write port, asynchronous read, so it maps to LUT RAM ----
  // Written from a struct array inside the state machine, synthesis built it from
  // 41664 flip-flops and a 32:1 mux, which made place and route take most of the build.
  (* ram_style = "distributed" *) logic [$bits(frame_t)-1:0] stk [MAXP];
  always_ff @(posedge clk) if (stk_we) stk[ply] <= push;
  assign stk_top = stk[ply - 5'd1];

  // ---- combinational helpers on the current frame ----
  logic       us, in_chk, illegal, qnode, cpromo, qpromo, sel_ok, is_cap, pieces;
  bb_t        own, opp, pawns, ep_bb, fsel, tg, abit, vbit, vcls, varr;
  logic [5:0] asq, vpick, tsq;
  move_t      mv_sel, killer_now;
  pos_t       mk, nullpos;
  logic [63:0] hk;
  logic signed [15:0] probe_s, store_s;

  always_comb begin
    us      = cur.pos.side;
    own     = occ_of(cur.pos, us);
    opp     = occ_of(cur.pos, ~us);
    pawns   = piece(cur.pos, us, P);
    ep_bb   = cur.pos.ep[6] ? 64'd1 << cur.pos.ep[5:0] : 64'd0;
    in_chk  = |(cur.att & piece(cur.pos, us, K));
    qnode   = cur.depth == 0;
    pieces  = |(piece(cur.pos, us, N) | piece(cur.pos, us, B) | piece(cur.pos, us, R) | piece(cur.pos, us, Q));
    killer_now = kill[ply];

    // next attacker of vsq: lowest piece type, then lowest square
    abit = '0;
    for (int a = K; a >= P; a--) if (|(cur.arem & piece(cur.pos, us, a))) abit = cur.arem & piece(cur.pos, us, a);
    abit   = abit & (~abit + 64'd1);
    asq    = lsb(abit);
    cpromo = pawns[asq] && (cur.vsq[5:3] == 3'd7 || cur.vsq[5:3] == 3'd0);

    // next victim square: most valuable class, then lowest square (en passant square = pawn)
    vcls = '0;
    for (int v = P; v <= Q; v++) begin
      varr = cur.vleft & (piece(cur.pos, ~us, v) | (v == P ? ep_bb : 64'd0));
      if (|varr) vcls = varr;
    end
    vbit  = vcls & (~vcls + 64'd1);
    vpick = lsb(vbit);

    // quiet phase
    tsq    = lsb(cur.to_rem);
    qpromo = pawns[cur.from_sq] && (tsq[5:3] == 3'd7 || tsq[5:3] == 3'd0);

    // the move GEN would make now (UPD: re-search the reduced move)
    if (state == S_UPD) mv_sel = cur.mv;
    else case (cur.phase)
      PH_TT:   mv_sel = cur.ttm;
      PH_CAP:  mv_sel = '{promo: cpromo ? 3'd4 - {1'b0, cur.promo} : 3'd0, to: cur.vsq, from: asq};
      PH_KILL: mv_sel = killer_now;
      default: mv_sel = '{promo: qpromo ? 3'd4 - {1'b0, cur.promo} : 3'd0, to: tsq, from: cur.from_sq};
    endcase

    // targets of one piece: the TT / killer move's from-square, or the next quiet piece
    case (cur.phase)
      PH_TT, PH_KILL: fsel = 64'd1 << mv_sel.from;
      default:        fsel = cur.from_rem & (~cur.from_rem + 64'd1);
    endcase
    tg = targets(cur.pos, fsel, cur.att);
    // TT / killer move is pseudo-legal here (also rejects move 0)
    sel_ok = own[mv_sel.from] && tg[mv_sel.to]
          && ((pawns[mv_sel.from] && (mv_sel.to[5:3] == 3'd7 || mv_sel.to[5:3] == 3'd0))
              ? (mv_sel.promo >= 3'(N) && mv_sel.promo <= 3'(Q)) : mv_sel.promo == 3'd0);
    is_cap = opp[mv_sel.to] || (pawns[mv_sel.from] && cur.pos.ep == {1'b1, mv_sel.to});

    mk = make(cur.pos, mv_sel);
    hk = hash_upd(cur.pos, mk, mv_sel, cur.hash);
    nullpos      = cur.pos;
    nullpos.side = ~us;
    nullpos.ep   = '0;

    // child.side is the opponent of the mover; the mover's king must not be attacked.
    illegal = |(attacks_by(child, child.side) & piece(child, ~child.side, K));

    probe_s = (tt_score > MATE - 64) ? tt_score - 16'(ply) : (tt_score < -MATE + 64) ? tt_score + 16'(ply) : tt_score;
    store_s = (retval > MATE - 64) ? retval + 16'(ply) : (retval < -MATE + 64) ? retval - 16'(ply) : retval;
    tt_wd = {cur.hash[63:32], (cur.bm != 0) ? cur.bm : cur.ttm, store_s, cur.depth,
             (retval <= cur.alpha0) ? T_UPPER : (retval >= cur.beta) ? T_LOWER : T_EXACT};

    // frame pushed when descending (null move, child, LMR re-search)
    push   = cur;
    stk_we = 1'b0;
    case (state)
      S_NULL: begin
        push.innull = 1'b1;
        stk_we      = 1'b1;
      end
      S_CHK: if (!illegal && !(perft_q && cur.depth == 4'd1)) begin
        push.legal = 1'b1;
        push.redu  = USE_LMR && !perft_q && cur.mvph == PH_QUIET && cur.depth >= 4'd3 && !in_chk && cur.quiets == 2'd3;
        if (cur.mvph == PH_QUIET && cur.quiets != 2'd3) push.quiets = cur.quiets + 2'd1;
        stk_we     = 1'b1;
      end
      S_UPD: if (!cur.innull && cur.redu && val > cur.alpha) begin
        push.redu = 1'b0;
        stk_we    = 1'b1;
      end
      default: ;
    endcase
  end

  eval #(.USE_EVAL2(USE_EVAL2)) u_eval (.clk(clk), .pos(cur.pos), .score(ev_score));

  assign busy = state != S_IDLE;

  always_ff @(posedge clk) begin
    tt_we <= 1'b0;  // registered write: address/data from the cycle before
    if (rst) begin
      state   <= S_IDLE;
      done    <= 1'b0;
      aborted <= 1'b0;
    end else if (abort && state != S_IDLE && state != S_CLR) begin
      state   <= S_IDLE;
      done    <= 1'b1;
      aborted <= 1'b1;
    end else begin
      case (state)
        S_IDLE: if (clear) begin
          clr_a <= '0;
          state <= S_CLR;
        end else if (start) begin
          cur.pos    <= pos_in;
          cur.hash   <= hash_in;
          cur.depth  <= depth;
          cur.alpha  <= alpha_in;
          cur.beta   <= beta_in;
          cur.nullok <= 1'b0;
          perft_q    <= perft;
          ply        <= '0;
          nodes      <= '0;
          leaves     <= '0;
          best       <= '0;
          kvalid     <= '0;
          done       <= 1'b0;
          aborted    <= 1'b0;
          state      <= S_INIT;
        end

        S_CLR: begin
          tt_we <= 1'b1;
          tt_wa <= clr_a;
          clr_a <= clr_a + 1'b1;
          if (&clr_a) state <= S_IDLE;
        end

        S_INIT: begin  // entering a node; the TT entry is read this cycle
          cur.att      <= attacks_by(cur.pos, ~us);
          cur.vleft    <= (opp & ~piece(cur.pos, ~us, K) | ep_bb) & attacks_by(cur.pos, us);
          cur.arem     <= '0;
          cur.from_rem <= own;
          cur.to_rem   <= '0;
          cur.promo    <= '0;
          cur.phase    <= PH_CAP;
          cur.alpha0   <= cur.alpha;
          cur.legal    <= 1'b0;
          cur.innull   <= 1'b0;
          cur.redu     <= 1'b0;
          cur.quiets   <= '0;
          cur.ttm      <= '0;
          cur.km       <= '0;
          cur.bm       <= '0;
          state        <= perft_q ? S_GEN : qnode ? S_QE1 : S_PROBE;
        end

        S_PROBE: begin
          cur.phase <= PH_TT;
          cur.ttm   <= tt_hit ? tt_move : 15'd0;
          if (tt_hit && ply != 0 && tt_depth >= cur.depth
              && (tt_flag == T_EXACT || (tt_flag == T_LOWER && probe_s >= cur.beta)
                  || (tt_flag == T_UPPER && probe_s <= cur.alpha))) begin
            retval  <= probe_s;
            nostore <= 1'b1;
            state   <= S_RET;
          end else if (USE_NMP && cur.nullok && cur.depth >= 4'd3 && ply != 0 && !in_chk && pieces)
            state <= S_NULL;
          else
            state <= S_GEN;
        end

        S_NULL: begin  // push the null move: side flips, no en passant, depth - 3, zero window at beta
          cur.pos    <= nullpos;
          cur.hash   <= cur.hash ^ ZSIDE ^ (cur.pos.ep[6] ? ZE[cur.pos.ep[2:0]] : 64'd0);
          cur.depth  <= cur.depth - 4'd3;
          cur.alpha  <= -$signed(cur.beta);
          cur.beta   <= -$signed(cur.beta) + 16'sd1;
          cur.nullok <= 1'b0;
          ply        <= ply + 5'd1;
          state      <= S_INIT;
        end

        S_QE1: state <= S_QE2;  // wait for the evaluator pipeline
        S_QE2: begin             // stand pat (not in check: then every evasion is searched)
          if (ply == 5'(MAXP - 1) || (!in_chk && ev_score >= cur.beta)) begin
            retval <= ev_score;
            state  <= S_RET;
          end else begin
            if (!in_chk && ev_score > cur.alpha) cur.alpha <= ev_score;
            state <= S_GEN;
          end
        end

        S_GEN: begin
          nostore <= 1'b0;
          case (cur.phase)
            PH_TT: begin
              cur.phase <= PH_CAP;
              if (cur.ttm != 0 && sel_ok) begin
                child    <= mk;
                chash    <= hk;
                cur.mv   <= mv_sel;
                cur.mvph <= PH_TT;
                state    <= S_CHK;
              end else cur.ttm <= '0;
            end
            PH_CAP: begin
              if (cur.arem != 0) begin  // next capture of vsq
                if (cpromo && cur.promo != 2'd3) cur.promo <= cur.promo + 2'd1;
                else begin
                  cur.promo <= '0;
                  cur.arem  <= cur.arem & ~abit;
                end
                if (mv_sel != cur.ttm) begin
                  child    <= mk;
                  chash    <= hk;
                  cur.mv   <= mv_sel;
                  cur.mvph <= PH_CAP;
                  state    <= S_CHK;
                end
              end else if (cur.vleft != 0) begin  // next victim
                cur.vsq   <= vpick;
                cur.vleft <= cur.vleft & ~vbit;
                cur.arem  <= attackers_to(cur.pos, vbit, us) & (opp[vpick] ? own : pawns);
              end else
                cur.phase <= (qnode && !in_chk) ? PH_END : (perft_q || qnode) ? PH_QUIET : PH_KILL;
            end
            PH_KILL: begin
              cur.phase <= PH_QUIET;
              if (USE_KILLER && kvalid[ply] && killer_now != cur.ttm && sel_ok && !is_cap) begin
                child    <= mk;
                chash    <= hk;
                cur.mv   <= mv_sel;
                cur.km   <= killer_now;
                cur.mvph <= PH_KILL;
                state    <= S_CHK;
              end
            end
            PH_QUIET: begin
              if (cur.to_rem != 0) begin  // next quiet move of the current piece
                if (qpromo && cur.promo != 2'd3) cur.promo <= cur.promo + 2'd1;
                else begin
                  cur.promo  <= '0;
                  cur.to_rem <= cur.to_rem & ~(cur.to_rem & (~cur.to_rem + 64'd1));
                end
                if (mv_sel != cur.ttm && mv_sel != cur.km) begin
                  child    <= mk;
                  chash    <= hk;
                  cur.mv   <= mv_sel;
                  cur.mvph <= PH_QUIET;
                  state    <= S_CHK;
                end
              end else if (cur.from_rem != 0) begin  // next piece: its non-capture targets
                cur.from_sq  <= lsb(cur.from_rem);
                cur.to_rem   <= tg & ~opp & ~((fsel & pawns) != 0 ? ep_bb : 64'd0);
                cur.from_rem <= cur.from_rem & ~fsel;
              end else cur.phase <= PH_END;
            end
            default: begin  // node exhausted
              retval <= ((qnode && !in_chk) || cur.legal) ? cur.alpha : in_chk ? -MATE + 16'(ply) : 16'sd0;
              state  <= S_RET;
            end
          endcase
        end

        S_CHK: begin
          if (illegal) state <= S_GEN;
          else begin
            cur.legal <= 1'b1;
            nodes     <= nodes + 48'd1;
            if (perft_q && cur.depth == 4'd1) begin
              leaves <= leaves + 64'd1;
              state  <= S_GEN;
            end else begin  // push (frame in the always_comb above) and descend
              cur.pos    <= child;
              cur.hash   <= chash;
              cur.depth  <= qnode ? 4'd0 : cur.depth - (push.redu ? 4'd2 : 4'd1);
              cur.alpha  <= -$signed(cur.beta);
              cur.beta   <= -$signed(cur.alpha);
              cur.nullok <= 1'b1;
              ply        <= ply + 5'd1;
              state      <= S_INIT;
            end
          end
        end

        S_RET: begin  // leave a node
          if (USE_TT && !perft_q && !qnode && !nostore) begin
            tt_we <= 1'b1;
            tt_wa <= cur.hash[TT_BITS-1:0];
          end
          if (ply == 0) begin
            score <= retval;
            done  <= 1'b1;
            state <= S_IDLE;
          end else begin
            cur   <= stk_top;
            ply   <= ply - 5'd1;
            val   <= -retval;
            state <= perft_q ? S_GEN : S_UPD;
          end
        end

        S_UPD: begin  // val = score of the child just searched, for the side to move in cur
          state <= S_GEN;
          if (cur.innull) begin
            cur.innull <= 1'b0;
            cur.phase  <= PH_TT;
            if (val >= cur.beta) begin
              retval  <= cur.beta;
              nostore <= 1'b1;
              state   <= S_RET;
            end
          end else if (cur.redu && val > cur.alpha) begin  // reduced move beat alpha: search it again at full depth
            cur.pos   <= mk;
            cur.hash  <= hk;
            cur.depth <= cur.depth - 4'd1;
            cur.alpha <= -$signed(cur.beta);
            cur.beta  <= -$signed(cur.alpha);
            cur.nullok <= 1'b1;
            ply       <= ply + 5'd1;
            state     <= S_INIT;
          end else begin
            cur.redu <= 1'b0;
            if (val > cur.alpha) begin
              cur.alpha <= val;
              cur.bm    <= cur.mv;
              if (ply == 0) best <= cur.mv;
              if (val >= cur.beta) begin  // cutoff
                retval  <= val;
                nostore <= 1'b0;
                if (!is_cap && !qnode) begin
                  kill[ply]   <= cur.mv;
                  kvalid[ply] <= 1'b1;
                end
                state <= S_RET;
              end
            end
          end
        end

        default: state <= S_IDLE;
      endcase
    end
  end

  // TT write data is formed from the frame in S_RET and written on the next edge.
endmodule
