// Independent GM-1000 strategic evaluation, stage B.
// Handcrafted experimental terms. No imported Stockfish tables or weights.
#pragma once
#include <algorithm>
#include <array>
#include <cstdlib>
#include "chess.hpp"
namespace gm12 {
using namespace chess;

struct Tapered {
    int middle = 0;
    int ending = 0;
    Tapered& operator+=(Tapered rhs) {
        middle += rhs.middle;
        ending += rhs.ending;
        return *this;
    }
    int blend(int phase) const {
        return (middle * phase + ending * (24-phase)) / 24;
    }
};
inline Tapered scaled(Tapered a, int n) {
    return {a.middle*n, a.ending*n};
}
inline int relative_rank(Color c, int sq) {
    return c == Color::WHITE ? sq/8 : 7-sq/8;
}
inline Bitboard forward(Color c, int sq) {
    const int rank = sq/8;
    return c == Color::WHITE
        ? (rank == 7 ? Bitboard{} : Bitboard(~0ULL << (8*(rank+1))))
        : (rank == 0 ? Bitboard{} : Bitboard((1ULL << (8*rank))-1));
}
inline Bitboard adjacent_files(int f) {
    constexpr uint64_t a = 0x0101010101010101ULL;
    return Bitboard((f > 0 ? a << (f-1) : 0ULL) |
                    (f < 7 ? a << (f+1) : 0ULL));
}
inline Bitboard file_mask(int f) {
    return Bitboard(0x0101010101010101ULL << f);
}
inline Bitboard pawn_attacks(Color c, Bitboard pawns) {
    constexpr uint64_t not_a = 0xfefefefefefefefeULL;
    constexpr uint64_t not_h = 0x7f7f7f7f7f7f7f7fULL;
    const auto v = pawns.getBits();
    if (c == Color::WHITE)
        return Bitboard(((v & not_a) << 7) | ((v & not_h) << 9));
    return Bitboard(((v & not_a) >> 9) | ((v & not_h) >> 7));
}
inline int king_distance(int a, int b) {
    return std::max(std::abs(a/8-b/8), std::abs(a%8-b%8));
}
inline int material_phase(const Board& b) {
    return std::min(24, b.pieces(PieceType::KNIGHT).count()
        + b.pieces(PieceType::BISHOP).count()
        + 2*b.pieces(PieceType::ROOK).count()
        + 4*b.pieces(PieceType::QUEEN).count());
}

struct PawnFeatures {
    Bitboard pawns;
    Bitboard enemy;
    Bitboard defended;
    Bitboard enemy_attacks;
    Bitboard occupied;
    int own_king;
    int enemy_king;
    Color color;
    Tapered passed(int sq) const {
        const int f = sq%8;
        const int rank = relative_rank(color,sq);
        if (enemy & forward(color,sq) & (file_mask(f)|adjacent_files(f)))
            return {};
        // Only reward the leading pawn on a file.
        if (pawns & forward(color,sq) & file_mask(f))
            return {};
        constexpr int mg[] = {0,0,4,10,22,40,70,0};
        constexpr int eg[] = {0,0,9,18,38,75,130,0};
        Tapered bonus{mg[rank],eg[rank]};
        if (defended.check(sq)) bonus += {5,12};
        const int next = sq + (color == Color::WHITE ? 8 : -8);
        if (next >= 0 && next < 64) {
            if (occupied.check(next)) bonus += {-4,-12};
            else if (!enemy_attacks.check(next)) bonus += {3,9};
            const int king_gap = king_distance(enemy_king,next)-king_distance(own_king,next);
            bonus.ending += std::clamp(king_gap,-4,4)*rank*2;
        }
        return bonus;
    }
    Tapered structure() const {
        Tapered score;
        auto remaining = pawns;
        while (remaining) {
            int sq = remaining.pop();
            const int f = sq%8;
            if (defended.check(sq)) score += {5,7};
            const int rank = sq/8;
            const auto neighbors = adjacent_files(f);
            if (pawns & neighbors & Bitboard(0xffULL << (8*rank)))
                score += {3,5};
            score += passed(sq);
        }
        return score;
    }
};

inline Bitboard piece_attacks(int kind, Square sq, Bitboard occupancy) {
    switch(kind) {
        case 1: return attacks::knight(sq);
        case 2: return attacks::bishop(sq,occupancy);
        case 3: return attacks::rook(sq,occupancy);
        case 4: return attacks::queen(sq,occupancy);
        default: return {};
    }
}
inline Tapered activity(const Board& b, Color side, const PawnFeatures& pf) {
    Tapered score;
    const auto own = b.us(side);
    const auto enemy = b.us(~side);
    const auto usable = ~own & ~pf.enemy_attacks;
    const auto occ = b.occ();
    const auto enemy_ring = attacks::king(b.kingSq(~side));
    int attackers = 0;
    int pressure = 0;
    constexpr int middle_weight[] = {0,3,3,2,1};
    constexpr int ending_weight[] = {0,2,3,3,2};
    constexpr int reference[] = {0,4,6,7,12};
    constexpr int attack_weight[] = {0,2,2,3,4};
    for (int kind=1; kind<=4; ++kind) {
        auto pieces = b.pieces(PieceType(static_cast<PieceType::underlying>(kind)),side);
        while (pieces) {
            const int sq = pieces.pop();
            auto attacks = piece_attacks(kind,Square(static_cast<Square::underlying>(sq)),occ);
            const int mobility = (attacks & usable).count()-reference[kind];
            score += {mobility*middle_weight[kind],mobility*ending_weight[kind]};
            const int hits = (attacks & enemy_ring & ~own).count();
            if (hits) {
                ++attackers;
                pressure += hits*attack_weight[kind];
            }
            if (kind == 3) {
                const auto file = file_mask(sq%8);
                if (!(file & pf.pawns))
                    score += (file & pf.enemy) ? Tapered{9,7} : Tapered{18,12};
                if (relative_rank(side,sq)==6 && relative_rank(side,pf.enemy_king)>=6)
                    score += {12,18};
            }
            if (kind == 1 && relative_rank(side,sq)>=3 && relative_rank(side,sq)<=5
                && pf.defended.check(sq)
                && !(pf.enemy & adjacent_files(sq%8) & forward(side,sq)))
                score += {13,8};
            if (kind == 2) {
                // Penalize bishops blocked by their own fixed central pawns.
                constexpr uint64_t center = 0x00003c3c3c3c0000ULL;
                auto own_center = pf.pawns & Bitboard(center);
                const bool dark = ((sq/8+sq%8)&1)!=0;
                const auto same = Bitboard(dark ? 0x55aa55aa55aa55aaULL : 0xaa55aa55aa55aa55ULL);
                score += scaled({-2,-3},(own_center&same).count());
            }
        }
    }
    if (attackers>=2)
        score.middle += std::min(65,pressure*(attackers-1)*2);
    return score;
}
inline Tapered shelter(const PawnFeatures& pf) {
    Tapered score;
    const int kf=pf.own_king%8;
    const int kr=relative_rank(pf.color,pf.own_king);
    if (kr>3) return {-12,0};
    for(int f=std::max(0,kf-1);f<=std::min(7,kf+1);++f) {
        auto cover=pf.pawns & file_mask(f) & forward(pf.color,pf.own_king);
        if (!cover) { score.middle-=9; continue; }
        const int closest=pf.color==Color::WHITE?cover.lsb():cover.msb();
        int distance=relative_rank(pf.color,closest)-kr;
        score.middle += distance==1?9:distance==2?4:-3;
    }
    return score;
}
inline int strategic_bonus(const Board& b) {
    Tapered scores[2];
    const auto phase=material_phase(b);
    for(int i=0;i<2;++i) {
        Color side=i?Color::BLACK:Color::WHITE;
        const auto own=b.pieces(PieceType::PAWN,side);
        const auto enemy=b.pieces(PieceType::PAWN,~side);
        PawnFeatures pf{own,enemy,pawn_attacks(side,own),pawn_attacks(~side,enemy),
            b.occ(),b.kingSq(side).index(),b.kingSq(~side).index(),side};
        scores[i] += pf.structure();
        scores[i] += activity(b,side,pf);
        scores[i] += shelter(pf);
    }
    const int diff=scores[0].blend(phase)-scores[1].blend(phase);
    return (b.sideToMove()==Color::WHITE?diff:-diff);
}
} // namespace gm12
