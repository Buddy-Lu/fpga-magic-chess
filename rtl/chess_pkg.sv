// chess_pkg.sv - bitboard types and combinational chess rules.
// Everything here is a pure function of constant-bounded loops, so each call
// unrolls into combinational logic. Mirrors sw/c/engine.c.
package chess_pkg;
  import pst_pkg::*;
  import zob_pkg::*;

  typedef logic [63:0] bb_t;
  localparam int P = 0, N = 1, B = 2, R = 3, Q = 4, K = 5;

  // Squares: a1 = 0, h8 = 63. bb[colour*6 + piece], colour 0 = white.
  // castle: bit0 WK, bit1 WQ, bit2 BK, bit3 BQ. ep: {valid, square}.
  typedef struct packed {
    logic [6:0]        ep;
    logic [3:0]        castle;
    logic              side;
    logic [11:0][63:0] bb;
  } pos_t;

  // promo: 0 = none, else piece index N..Q.
  typedef struct packed {
    logic [2:0] promo;
    logic [5:0] to;
    logic [5:0] from;
  } move_t;

  localparam logic signed [15:0] MATE = 16'sd30000;
  localparam logic signed [15:0] INF  = 16'sd32000;
  localparam bb_t FA = 64'h0101010101010101;
  localparam bb_t FH = 64'h8080808080808080;

  // One step in direction d: 0 N, 1 S, 2 E, 3 W, 4 NE, 5 NW, 6 SE, 7 SW.
  function automatic bb_t sh(input bb_t b, input int d);
    case (d)
      0: return b << 8;
      1: return b >> 8;
      2: return (b << 1) & ~FA;
      3: return (b >> 1) & ~FH;
      4: return (b << 9) & ~FA;
      5: return (b << 7) & ~FH;
      6: return (b >> 7) & ~FA;
      default: return (b >> 9) & ~FH;
    endcase
  endfunction

  // Sliding attacks of every piece in g along directions d0..d1-1, stopping at occ.
  function automatic bb_t slide(input bb_t g, input bb_t occ, input int d0, input int d1);
    bb_t a, t;
    a = '0;
    for (int d = d0; d < d1; d++) begin
      t = g;
      for (int i = 0; i < 7; i++) begin
        t = sh(t, d);
        a |= t;
        t &= ~occ;
      end
    end
    return a;
  endfunction

  function automatic bb_t knight(input bb_t b);
    bb_t h1, h2;
    h1 = ((b >> 1) & ~FH) | ((b << 1) & ~FA);
    h2 = ((b >> 2) & ~(FH | FH >> 1)) | ((b << 2) & ~(FA | FA << 1));
    return (h1 << 16) | (h1 >> 16) | (h2 << 8) | (h2 >> 8);
  endfunction

  function automatic bb_t king(input bb_t b);
    bb_t a, c;
    a = ((b << 1) & ~FA) | ((b >> 1) & ~FH);
    c = b | a;
    return a | (c << 8) | (c >> 8);
  endfunction

  function automatic bb_t piece(input pos_t p, input logic c, input int pc);
    return c ? p.bb[6 + pc] : p.bb[pc];
  endfunction

  function automatic bb_t occ_of(input pos_t p, input logic c);
    bb_t o;
    o = '0;
    for (int i = 0; i < 6; i++) o |= piece(p, c, i);
    return o;
  endfunction

  // Every square attacked by colour c.
  function automatic bb_t attacks_by(input pos_t p, input logic c);
    bb_t all, pw;
    all = occ_of(p, 1'b0) | occ_of(p, 1'b1);
    pw  = piece(p, c, P);
    return (c ? (sh(pw, 6) | sh(pw, 7)) : (sh(pw, 4) | sh(pw, 5)))
         | knight(piece(p, c, N)) | king(piece(p, c, K))
         | slide(piece(p, c, B) | piece(p, c, Q), all, 4, 8)
         | slide(piece(p, c, R) | piece(p, c, Q), all, 0, 4);
  endfunction

  function automatic logic castle_blocked(input bb_t all, input bb_t att, input logic us, input logic qside);
    logic [7:0] occ_r, att_r;
    occ_r = us ? all[63:56] : all[7:0];
    att_r = us ? att[63:56] : att[7:0];
    return qside ? (|(occ_r & 8'h0E) || |(att_r & 8'h18)) : (|(occ_r & 8'h60) || |(att_r & 8'h30));
  endfunction

  // Pseudo-legal targets of the side-to-move piece on the one-hot square fb.
  // enemy_att = attacks_by(p, ~p.side), passed in so it can be registered once per node.
  function automatic bb_t targets(input pos_t p, input bb_t fb, input bb_t enemy_att);
    logic us;
    bb_t own, opp, all, e, one, t;
    logic [1:0] rights;
    us  = p.side;
    own = occ_of(p, us);
    opp = occ_of(p, ~us);
    all = own | opp;
    t   = '0;
    if (|(piece(p, us, P) & fb)) begin
      e = opp | (p.ep[6] ? 64'd1 << p.ep[5:0] : 64'd0);
      if (!us) begin
        one = (fb << 8) & ~all;
        t = one | (((one & 64'h0000000000FF0000) << 8) & ~all) | ((sh(fb, 4) | sh(fb, 5)) & e);
      end else begin
        one = (fb >> 8) & ~all;
        t = one | (((one & 64'h0000FF0000000000) >> 8) & ~all) | ((sh(fb, 6) | sh(fb, 7)) & e);
      end
    end
    if (|(piece(p, us, N) & fb)) t = knight(fb) & ~own;
    if (|((piece(p, us, B) | piece(p, us, Q)) & fb)) t |= slide(fb, all, 4, 8) & ~own;
    if (|((piece(p, us, R) | piece(p, us, Q)) & fb)) t |= slide(fb, all, 0, 4) & ~own;
    if (|(piece(p, us, K) & fb)) begin
      t      = king(fb) & ~own;
      rights = us ? p.castle[3:2] : p.castle[1:0];
      // Kingside: f,g empty; e,f not attacked. Queenside: b,c,d empty; e,d not attacked.
      if (rights[0] && !castle_blocked(all, enemy_att, us, 1'b0)) t |= us ? 64'h40 << 56 : 64'h40;
      if (rights[1] && !castle_blocked(all, enemy_att, us, 1'b1)) t |= us ? 64'h04 << 56 : 64'h04;
    end
    return t;
  endfunction

  function automatic pos_t make(input pos_t p, input move_t m);
    pos_t o;
    logic us;
    bb_t fb, tb, ft, x, y;
    logic [2:0] pc, dst;
    logic [3:0] clr;
    us = p.side;
    fb = 64'd1 << m.from;
    tb = 64'd1 << m.to;
    pc = '0;
    for (int i = 0; i < 6; i++) if (|(piece(p, us, i) & fb)) pc = 3'(i);
    dst = (m.promo != 0) ? m.promo : pc;
    o = p;
    for (int i = 0; i < 6; i++) begin
      // mover's piece i
      x = piece(p, us, i);
      if (pc == 3'(i)) x &= ~fb;
      if (dst == 3'(i)) x |= tb;
      if (i == R && pc == 3'(K)) begin
        if (m.to == m.from + 6'd2) x ^= (tb << 1) | (tb >> 1);  // h-rook to f
        if (m.from == m.to + 6'd2) x ^= (tb >> 2) | (tb << 1);  // a-rook to d
      end
      // opponent's piece i
      y = piece(p, ~us, i) & ~tb;
      if (i == P && pc == 3'(P) && p.ep == {1'b1, m.to}) y &= ~(us ? tb << 8 : tb >> 8);
      o.bb[(us ? 6 : 0) + i] = x;
      o.bb[(us ? 0 : 6) + i] = y;
    end
    o.ep = (pc == 3'(P) && (m.from ^ m.to) == 6'd16) ? {1'b1, us ? m.from - 6'd8 : m.from + 6'd8} : 7'd0;
    ft  = fb | tb;
    clr = {ft[56] | ft[60], ft[63] | ft[60], ft[0] | ft[4], ft[7] | ft[4]};
    o.castle = p.castle & ~clr;
    o.side   = ~us;
    return o;
  endfunction

  // Index of the lowest set bit (0 when b is empty).
  function automatic logic [5:0] lsb(input bb_t b);
    logic [5:0] r;
    r = '0;
    for (int i = 63; i >= 0; i--) if (b[i]) r = 6'(i);
    return r;
  endfunction

  // Pieces of colour c attacking the one-hot square sb.
  function automatic bb_t attackers_to(input pos_t p, input bb_t sb, input logic c);
    bb_t all, pw;
    all = occ_of(p, 1'b0) | occ_of(p, 1'b1);
    pw  = c ? (sh(sb, 4) | sh(sb, 5)) : (sh(sb, 6) | sh(sb, 7));
    return (pw & piece(p, c, P)) | (knight(sb) & piece(p, c, N)) | (king(sb) & piece(p, c, K))
         | (slide(sb, all, 4, 8) & (piece(p, c, B) | piece(p, c, Q)))
         | (slide(sb, all, 0, 4) & (piece(p, c, R) | piece(p, c, Q)));
  endfunction

  // ---- Zobrist hashing, same keys and update as sw/c/engine.c ----
  function automatic logic [63:0] zkey(input logic [3:0] pc12, input logic [5:0] sq);
    logic [127:0] d;
    d = {ZP[pc12], ZP[pc12]} << sq;  // rotate left by sq
    return d[127:64] ^ ZS[sq];
  endfunction

  // Hash of c = make(p, m), from h = hash of p.
  function automatic logic [63:0] hash_upd(input pos_t p, input pos_t c, input move_t m, input logic [63:0] h);
    logic us;
    logic [2:0] pc, dst, cap;
    logic [3:0] o, t;
    logic cp;
    us  = p.side;
    o   = us ? 4'd6 : 4'd0;
    t   = us ? 4'd0 : 4'd6;
    pc  = '0;
    cap = '0;
    cp  = 1'b0;
    for (int i = 0; i < 6; i++) begin
      if (piece(p, us, i)[m.from]) pc = 3'(i);
      if (piece(p, ~us, i)[m.to]) begin cap = 3'(i); cp = 1'b1; end
    end
    dst = (m.promo != 0) ? m.promo : pc;
    h ^= ZSIDE ^ ZC[p.castle] ^ ZC[c.castle];
    if (p.ep[6]) h ^= ZE[p.ep[2:0]];
    if (c.ep[6]) h ^= ZE[c.ep[2:0]];
    h ^= zkey(o + 4'(pc), m.from) ^ zkey(o + 4'(dst), m.to);
    if (cp) h ^= zkey(t + 4'(cap), m.to);
    if (pc == 3'(P) && p.ep == {1'b1, m.to}) h ^= zkey(t, us ? m.to + 6'd8 : m.to - 6'd8);
    if (pc == 3'(K) && m.to == m.from + 6'd2) h ^= zkey(o + 4'(R), m.to + 6'd1) ^ zkey(o + 4'(R), m.to - 6'd1);
    if (pc == 3'(K) && m.from == m.to + 6'd2) h ^= zkey(o + 4'(R), m.to - 6'd2) ^ zkey(o + 4'(R), m.to + 6'd1);
    return h;
  endfunction
endpackage
