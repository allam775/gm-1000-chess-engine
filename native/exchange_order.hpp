// GM-1000 independent exchange-ordering experiment.
// Original implementation using the existing MIT chess-rules API.
// An estimate for move ordering only: pins and king legality are not
// resolved here. Never use this value as a proof for pruning.
#pragma once
namespace gm12 {
using namespace chess;
inline int exchange_value(PieceType p) {
    constexpr int value[] = {100,320,335,500,900,20000,0};
    return value[static_cast<int>(p.internal())];
}
inline Bitboard type_attackers(const Board& b, Color side, Square target,
                               Bitboard occupied, int kind) {
    Bitboard rays;
    switch(kind) {
        case 0: rays = attacks::pawn(~side, target); break;
        case 1: rays = attacks::knight(target); break;
        case 2: rays = attacks::bishop(target, occupied); break;
        case 3: rays = attacks::rook(target, occupied); break;
        case 4: rays = attacks::queen(target, occupied); break;
        case 5: rays = attacks::king(target); break;
        default: return Bitboard{};
    }
    return rays & occupied & b.pieces(PieceType(static_cast<PieceType::underlying>(kind)), side);
}
inline int approximate_exchange(const Board& b, Move m) {
    // En passant and promotions need special material bookkeeping; caller
    // uses the reference legal exchange evaluator for those initial moves.
    int gains[32] = {};
    const Square target = m.to();
    auto occupied = b.occ();
    occupied.clear(m.from().index());
    occupied.clear(target.index());
    // The target occupant is tracked by value, not by a bit in occupied.
    // Slider rays originate at target, so its occupancy is immaterial.
    int victim = exchange_value(b.at<PieceType>(m.from()));
    gains[0] = exchange_value(b.getCapturing<PieceType>(m));
    Color side = ~b.sideToMove();
    int count = 0;
    while (count < 30 && victim < 20000) {
        int kind = 0;
        Bitboard candidates;
        for (; kind < 6; ++kind) {
            candidates = type_attackers(b, side, target, occupied, kind);
            if (candidates) break;
        }
        if (kind == 6) break;
        const int from = candidates.lsb();
        int promotion = 0;
        if (kind == 0 && (target.index()/8 == (side == Color::WHITE ? 7 : 0)))
            promotion = 800;
        ++count;
        gains[count] = victim + promotion - gains[count-1];
        victim = exchange_value(PieceType(static_cast<PieceType::underlying>(kind))) + promotion;
        occupied.clear(from);
        side = ~side;
    }
    for (; count > 0; --count)
        gains[count-1] = -std::max(-gains[count-1], gains[count]);
    return gains[0];
}
} // namespace gm12
