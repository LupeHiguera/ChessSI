"""CSNT bitboard decoding and pairwise feature transformer from Gemini 4 Neon's trainer."""

import functools
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import torch


@functools.cache
def fast_nnue_kernels():
    """Compile the perspective decoders and pairwise training kernels on first use."""
    import cupy
    code = r"""
    __device__ __forceinline__ unsigned short f32_to_f16(float x) {
        unsigned short h;
        asm("cvt.rn.f16.f32 %0, %1;" : "=h"(h) : "f"(x));
        return h;
    }
    __device__ __forceinline__ float f16_to_f32(unsigned short h) {
        float x;
        asm("cvt.f32.f16 %0, %1;" : "=f"(x) : "h"(h));
        return x;
    }
    __device__ __forceinline__ uint2 pack4_f16(float a, float b, float c, float d) {
        unsigned short h0 = f32_to_f16(fminf(fmaxf(a, -2.0f), 2.0f));
        unsigned short h1 = f32_to_f16(fminf(fmaxf(b, -2.0f), 2.0f));
        unsigned short h2 = f32_to_f16(fminf(fmaxf(c, -2.0f), 2.0f));
        unsigned short h3 = f32_to_f16(fminf(fmaxf(d, -2.0f), 2.0f));
        return make_uint2((unsigned)h0 | ((unsigned)h1 << 16), (unsigned)h2 | ((unsigned)h3 << 16));
    }

    extern "C" {

    __global__ void decode_views_kernel(
        const unsigned long long* __restrict__ occ,
        const unsigned char* __restrict__ pcs,
        const unsigned char* __restrict__ white,
        const int* __restrict__ bucket_lut,
        int* __restrict__ out_feats,
        long long* __restrict__ out_ob,
        int N, int use_mirror, int use_kb, int out_buckets
    ) {
        int row = blockIdx.x * blockDim.x + threadIdx.x;
        if (row >= N) return;
        unsigned long long b = occ[row];
        const unsigned char* pr = pcs + (size_t)row * 16;
        unsigned char sqs[32];
        unsigned char pvs[32];
        int wk = 0, bk = 0, cnt = 0;
        while (b && cnt < 32) {
            int sq = __ffsll(b) - 1;
            b &= b - 1;
            unsigned char byte = pr[cnt >> 1];
            unsigned char pc = (cnt & 1) ? (byte >> 4) : (byte & 15);
            sqs[cnt] = (unsigned char)sq;
            pvs[cnt] = pc;
            if (pc == 5) wk = sq;
            else if (pc == 11) bk = sq;
            ++cnt;
        }
        int flip_w = (use_mirror && (wk & 4)) ? 7 : 0;
        int bk_rel = bk ^ 56;
        int flip_b = (use_mirror && (bk_rel & 4)) ? 7 : 0;
        int off_w = 0, off_b = 0;
        if (use_kb) {
            int mwk = wk ^ flip_w;
            int mbk = bk_rel ^ flip_b;
            off_w = bucket_lut[(mwk >> 3) * 4 + (mwk & 3)] * 768;
            off_b = bucket_lut[(mbk >> 3) * 4 + (mbk & 3)] * 768;
        }
        int is_w = white[row] != 0;
        int* stm_row  = out_feats + (size_t)row * 32;
        int* nstm_row = out_feats + (size_t)(row + N) * 32;
        int* w_dst = is_w ? stm_row : nstm_row;
        int* b_dst = is_w ? nstm_row : stm_row;
        for (int i = 0; i < cnt; ++i) {
            int sq = sqs[i];
            int pc = pvs[i];
            w_dst[i] = off_w + pc * 64 + (sq ^ flip_w);
            int bpc = (pc < 6) ? (pc + 6) : (pc - 6);
            b_dst[i] = off_b + bpc * 64 + ((sq ^ 56) ^ flip_b);
        }
        for (int i = cnt; i < 32; ++i) {
            w_dst[i] = -1;
            b_dst[i] = -1;
        }
        if (out_ob != nullptr) {
            int ob = (cnt - 2) / 4;
            if (ob < 0) ob = 0;
            if (ob >= out_buckets) ob = out_buckets - 1;
            out_ob[row] = (long long)ob;
        }
    }

    __global__ void clip_factorized_kernel(
        float* __restrict__ base_ft,
        float* __restrict__ bucket_ft,
        int K, int PAD_H4, float lim
    ) {
        int idx4 = blockIdx.x * blockDim.x + threadIdx.x;
        if (idx4 >= PAD_H4) return;
        float4* bptr = (float4*)base_ft;
        float4 b = bptr[idx4];
        b.x = fminf(fmaxf(b.x, -lim), lim);
        b.y = fminf(fmaxf(b.y, -lim), lim);
        b.z = fminf(fmaxf(b.z, -lim), lim);
        b.w = fminf(fmaxf(b.w, -lim), lim);
        bptr[idx4] = b;
        for (int k = 0; k < K; ++k) {
            float4* kptr = ((float4*)bucket_ft) + (size_t)k * PAD_H4 + idx4;
            float4 r = *kptr;
            r.x = fminf(fmaxf(r.x + b.x, -lim), lim) - b.x;
            r.y = fminf(fmaxf(r.y + b.y, -lim), lim) - b.y;
            r.z = fminf(fmaxf(r.z + b.z, -lim), lim) - b.z;
            r.w = fminf(fmaxf(r.w + b.w, -lim), lim) - b.w;
            *kptr = r;
        }
    }

    __global__ void sparse_ft_pw_fwd_v2(
        const int* __restrict__ feats,
        const float4* __restrict__ weight4,
        const float4* __restrict__ bias4,
        uint2* __restrict__ pre_out,
        float4* __restrict__ act_out,
        int N, int H4
    ) {
        __shared__ int s_feat[4 * 32];
        int row0 = blockIdx.x * 4;
        int rows = min(4, N - row0);
        int tid = threadIdx.x;
        int halfH4 = H4 >> 1;
        int h4 = blockIdx.y * blockDim.x + tid;
        if (tid < rows * 32) s_feat[tid] = feats[(size_t)row0 * 32 + tid];
        __syncthreads();
        if (h4 >= halfH4) return;
        float4 b0 = bias4[h4];
        float4 b1 = bias4[h4 + halfH4];
        for (int r = 0; r < rows; ++r) {
            float4 a0 = b0, a1 = b1;
            const int* rf = s_feat + r * 32;
            #pragma unroll 4
            for (int i = 0; i < 32; ++i) {
                int idx = rf[i];
                if (idx < 0) break;
                const float4* wrow = weight4 + (size_t)idx * H4;
                float4 w0 = wrow[h4];
                float4 w1 = wrow[h4 + halfH4];
                a0.x += w0.x; a0.y += w0.y; a0.z += w0.z; a0.w += w0.w;
                a1.x += w1.x; a1.y += w1.y; a1.z += w1.z; a1.w += w1.w;
            }
            size_t prow = (size_t)(row0 + r) * H4;
            pre_out[prow + h4]          = pack4_f16(a0.x, a0.y, a0.z, a0.w);
            pre_out[prow + h4 + halfH4] = pack4_f16(a1.x, a1.y, a1.z, a1.w);
            float c0x = fminf(fmaxf(a0.x, 0.0f), 1.0f), c1x = fminf(fmaxf(a1.x, 0.0f), 1.0f);
            float c0y = fminf(fmaxf(a0.y, 0.0f), 1.0f), c1y = fminf(fmaxf(a1.y, 0.0f), 1.0f);
            float c0z = fminf(fmaxf(a0.z, 0.0f), 1.0f), c1z = fminf(fmaxf(a1.z, 0.0f), 1.0f);
            float c0w = fminf(fmaxf(a0.w, 0.0f), 1.0f), c1w = fminf(fmaxf(a1.w, 0.0f), 1.0f);
            act_out[(size_t)(row0 + r) * halfH4 + h4] = make_float4(c0x * c1x, c0y * c1y, c0z * c1z, c0w * c1w);
        }
    }

    __global__ void sparse_ft_pw_bwd_v2(
        const int* __restrict__ feats,
        const uint2* __restrict__ pre_out,
        const float4* __restrict__ grad_act,
        float* __restrict__ grad_weight,
        float* __restrict__ grad_bias,
        int N, int H
    ) {
        __shared__ int s_feat[16 * 32];
        int row0 = blockIdx.x * 16;
        int rows = min(16, N - row0);
        int tid = threadIdx.x;
        int halfH = H >> 1;
        int H4 = H >> 2;
        int halfH4 = halfH >> 2;
        int h4 = blockIdx.y * blockDim.x + tid;
        for (int i = tid; i < rows * 32; i += blockDim.x)
            s_feat[i] = feats[(size_t)row0 * 32 + i];
        __syncthreads();
        if (h4 >= halfH4) return;
        int h = h4 << 2;
        float gb00 = 0.0f, gb01 = 0.0f, gb02 = 0.0f, gb03 = 0.0f;
        float gb10 = 0.0f, gb11 = 0.0f, gb12 = 0.0f, gb13 = 0.0f;
        for (int r = 0; r < rows; ++r) {
            size_t prow = (size_t)(row0 + r) * H4;
            uint2 p0 = pre_out[prow + h4];
            uint2 p1 = pre_out[prow + h4 + halfH4];
            float a00 = f16_to_f32((unsigned short)(p0.x & 0xFFFFu));
            float a01 = f16_to_f32((unsigned short)(p0.x >> 16));
            float a02 = f16_to_f32((unsigned short)(p0.y & 0xFFFFu));
            float a03 = f16_to_f32((unsigned short)(p0.y >> 16));
            float a10 = f16_to_f32((unsigned short)(p1.x & 0xFFFFu));
            float a11 = f16_to_f32((unsigned short)(p1.x >> 16));
            float a12 = f16_to_f32((unsigned short)(p1.y & 0xFFFFu));
            float a13 = f16_to_f32((unsigned short)(p1.y >> 16));
            float4 ga = grad_act[(size_t)(row0 + r) * halfH4 + h4];
            float g00 = (a00 > 0.0f && a00 < 1.0f) ? (ga.x * fminf(fmaxf(a10, 0.0f), 1.0f)) : 0.0f;
            float g01 = (a01 > 0.0f && a01 < 1.0f) ? (ga.y * fminf(fmaxf(a11, 0.0f), 1.0f)) : 0.0f;
            float g02 = (a02 > 0.0f && a02 < 1.0f) ? (ga.z * fminf(fmaxf(a12, 0.0f), 1.0f)) : 0.0f;
            float g03 = (a03 > 0.0f && a03 < 1.0f) ? (ga.w * fminf(fmaxf(a13, 0.0f), 1.0f)) : 0.0f;
            float g10 = (a10 > 0.0f && a10 < 1.0f) ? (ga.x * fminf(fmaxf(a00, 0.0f), 1.0f)) : 0.0f;
            float g11 = (a11 > 0.0f && a11 < 1.0f) ? (ga.y * fminf(fmaxf(a01, 0.0f), 1.0f)) : 0.0f;
            float g12 = (a12 > 0.0f && a12 < 1.0f) ? (ga.z * fminf(fmaxf(a02, 0.0f), 1.0f)) : 0.0f;
            float g13 = (a13 > 0.0f && a13 < 1.0f) ? (ga.w * fminf(fmaxf(a03, 0.0f), 1.0f)) : 0.0f;
            if (g00 == 0.0f && g01 == 0.0f && g02 == 0.0f && g03 == 0.0f &&
                g10 == 0.0f && g11 == 0.0f && g12 == 0.0f && g13 == 0.0f) continue;
            gb00 += g00; gb01 += g01; gb02 += g02; gb03 += g03;
            gb10 += g10; gb11 += g11; gb12 += g12; gb13 += g13;
            const int* rf = s_feat + r * 32;
            #pragma unroll 4
            for (int i = 0; i < 32; ++i) {
                int idx = rf[i];
                if (idx < 0) break;
                float* gw = grad_weight + (size_t)idx * H + h;
                if (g00 != 0.0f) atomicAdd(gw + 0, g00);
                if (g01 != 0.0f) atomicAdd(gw + 1, g01);
                if (g02 != 0.0f) atomicAdd(gw + 2, g02);
                if (g03 != 0.0f) atomicAdd(gw + 3, g03);
                if (g10 != 0.0f) atomicAdd(gw + halfH + 0, g10);
                if (g11 != 0.0f) atomicAdd(gw + halfH + 1, g11);
                if (g12 != 0.0f) atomicAdd(gw + halfH + 2, g12);
                if (g13 != 0.0f) atomicAdd(gw + halfH + 3, g13);
            }
        }
        if (gb00 != 0.0f) atomicAdd(grad_bias + h + 0, gb00);
        if (gb01 != 0.0f) atomicAdd(grad_bias + h + 1, gb01);
        if (gb02 != 0.0f) atomicAdd(grad_bias + h + 2, gb02);
        if (gb03 != 0.0f) atomicAdd(grad_bias + h + 3, gb03);
        if (gb10 != 0.0f) atomicAdd(grad_bias + h + halfH + 0, gb10);
        if (gb11 != 0.0f) atomicAdd(grad_bias + h + halfH + 1, gb11);
        if (gb12 != 0.0f) atomicAdd(grad_bias + h + halfH + 2, gb12);
        if (gb13 != 0.0f) atomicAdd(grad_bias + h + halfH + 3, gb13);
    }

    __device__ __forceinline__ unsigned long long d_knight_att(int sq) {
        unsigned long long b = 1ULL << sq;
        const unsigned long long notA  = 0xfefefefefefefefeULL;
        const unsigned long long notAB = 0xfcfcfcfcfcfcfcfcULL;
        const unsigned long long notH  = 0x7f7f7f7f7f7f7f7fULL;
        const unsigned long long notGH = 0x3f3f3f3f3f3f3f3fULL;
        return ((b & notA)  << 15) | ((b & notH)  << 17)
             | ((b & notAB) << 6)  | ((b & notGH) << 10)
             | ((b & notH)  >> 15) | ((b & notA)  >> 17)
             | ((b & notGH) >> 6)  | ((b & notAB) >> 10);
    }

    __device__ __forceinline__ unsigned long long d_king_att(int sq) {
        unsigned long long b = 1ULL << sq;
        const unsigned long long notA = 0xfefefefefefefefeULL;
        const unsigned long long notH = 0x7f7f7f7f7f7f7f7fULL;
        unsigned long long r = ((b & notA) >> 1) | ((b & notH) << 1);
        unsigned long long u = b | r;
        return r | (u << 8) | (u >> 8);
    }

    __device__ __forceinline__ unsigned long long d_ray_att(int sq, unsigned long long occ, int df, int dr) {
        unsigned long long a = 0;
        int f = (sq & 7) + df;
        int r = (sq >> 3) + dr;
        while (f >= 0 && f < 8 && r >= 0 && r < 8) {
            unsigned long long bit = 1ULL << ((r << 3) | f);
            a |= bit;
            if (occ & bit) break;
            f += df;
            r += dr;
        }
        return a;
    }

    __global__ void decode_threats_kernel(
        const unsigned long long* __restrict__ occ_arr,
        const unsigned char* __restrict__ pcs_arr,
        const unsigned char* __restrict__ white_arr,
        int* __restrict__ out_tfeats,
        int N, int nChan
    ) {
        int row = blockIdx.x * blockDim.x + threadIdx.x;
        if (row >= N) return;
        unsigned long long occ = occ_arr[row];
        const unsigned char* pr = pcs_arr + (size_t)row * 16;
        unsigned long long bb_color[2] = {0ULL, 0ULL};
        unsigned long long wp = 0ULL, bp = 0ULL;
        unsigned long long wr = 0ULL, br = 0ULL, wq = 0ULL, bq = 0ULL;
        unsigned long long minorAtt[2] = {0ULL, 0ULL};
        unsigned long long rookAtt[2] = {0ULL, 0ULL};
        unsigned long long majorAtt[2] = {0ULL, 0ULL};
        unsigned long long kingAtt[2] = {0ULL, 0ULL};
        unsigned char pt_on_sq[64];
        int wk = 0, bk = 0, cnt = 0;
        unsigned long long b = occ;
        while (b && cnt < 32) {
            int sq = __ffsll(b) - 1;
            b &= b - 1;
            unsigned char byte = pr[cnt >> 1];
            unsigned char pc = (cnt & 1) ? (byte >> 4) : (byte & 15);
            int c = (pc >= 6) ? 1 : 0;
            int pt = c ? (pc - 6) : pc;
            pt_on_sq[sq] = (unsigned char)pt;
            unsigned long long bit = 1ULL << sq;
            bb_color[c] |= bit;
            if (pt == 0) {
                if (c == 0) wp |= bit; else bp |= bit;
            } else if (pt == 1) {
                minorAtt[c] |= d_knight_att(sq);
            } else if (pt == 2) {
                minorAtt[c] |= d_ray_att(sq, occ, 1, 1) | d_ray_att(sq, occ, -1, 1)
                             | d_ray_att(sq, occ, 1, -1) | d_ray_att(sq, occ, -1, -1);
            } else if (pt == 3) {
                if (c == 0) wr |= bit; else br |= bit;
                unsigned long long ra = d_ray_att(sq, occ, 1, 0) | d_ray_att(sq, occ, -1, 0)
                                      | d_ray_att(sq, occ, 0, 1) | d_ray_att(sq, occ, 0, -1);
                rookAtt[c] |= ra;
                majorAtt[c] |= ra;
            } else if (pt == 4) {
                if (c == 0) wq |= bit; else bq |= bit;
                majorAtt[c] |= d_ray_att(sq, occ, 1, 1) | d_ray_att(sq, occ, -1, 1)
                             | d_ray_att(sq, occ, 1, -1) | d_ray_att(sq, occ, -1, -1)
                             | d_ray_att(sq, occ, 1, 0) | d_ray_att(sq, occ, -1, 0)
                             | d_ray_att(sq, occ, 0, 1) | d_ray_att(sq, occ, 0, -1);
            } else {
                kingAtt[c] |= d_king_att(sq);
                if (c == 0) wk = sq; else bk = sq;
            }
            ++cnt;
        }
        const unsigned long long notA = 0xfefefefefefefefeULL;
        const unsigned long long notH = 0x7f7f7f7f7f7f7f7fULL;
        unsigned long long pawnAtt[2];
        pawnAtt[0] = ((wp & notA) << 7) | ((wp & notH) << 9);
        pawnAtt[1] = ((bp & notA) >> 9) | ((bp & notH) >> 7);
        unsigned long long anyAtt[2];
        anyAtt[0] = pawnAtt[0] | minorAtt[0] | majorAtt[0] | kingAtt[0];
        anyAtt[1] = pawnAtt[1] | minorAtt[1] | majorAtt[1] | kingAtt[1];

        int orientW = (wk & 4) ? 7 : 0;
        int orientB = 56 ^ ((bk & 4) ? 7 : 0);
        int is_w = white_arr[row] != 0;
        int* stm_row  = out_tfeats + (size_t)row * 32;
        int* nstm_row = out_tfeats + (size_t)(row + N) * 32;
        int* w_dst = is_w ? stm_row : nstm_row;
        int* b_dst = is_w ? nstm_row : stm_row;

        unsigned long long masks[8][2];
        int tType[8];
        if (nChan == 4) {
            masks[0][0] = bb_color[0] & anyAtt[1] & ~anyAtt[0]; masks[0][1] = bb_color[1] & anyAtt[0] & ~anyAtt[1]; tType[0] = 3;
            masks[1][0] = bb_color[0] & pawnAtt[1];             masks[1][1] = bb_color[1] & pawnAtt[0];             tType[1] = 0;
            masks[2][0] = bb_color[0] & minorAtt[1];            masks[2][1] = bb_color[1] & minorAtt[0];            tType[2] = 1;
            masks[3][0] = bb_color[0] & majorAtt[1];            masks[3][1] = bb_color[1] & majorAtt[0];            tType[3] = 2;
        } else {
            unsigned long long wkb = 1ULL << wk, bkb = 1ULL << bk;
            unsigned long long bA = bp >> 8; bA |= bA >> 8; bA |= bA >> 16; bA |= bA >> 32;
            unsigned long long blkW = bA | ((bA & notA) >> 1) | ((bA & notH) << 1);
            unsigned long long wA = wp << 8; wA |= wA << 8; wA |= wA << 16; wA |= wA << 32;
            unsigned long long blkB = wA | ((wA & notA) >> 1) | ((wA & notH) << 1);
            masks[0][0] = bb_color[0] & anyAtt[1] & ~anyAtt[0]; masks[0][1] = bb_color[1] & anyAtt[0] & ~anyAtt[1]; tType[0] = 3;
            masks[1][0] = ((bb_color[0] & ~wp & ~wkb) & pawnAtt[1]) | ((wr | wq) & minorAtt[1]) | (wq & rookAtt[1]);
            masks[1][1] = ((bb_color[1] & ~bp & ~bkb) & pawnAtt[0]) | ((br | bq) & minorAtt[0]) | (bq & rookAtt[0]);
            tType[1] = 4;
            masks[2][0] = wp & ~blkW;                           masks[2][1] = bp & ~blkB;                           tType[2] = 7;
            masks[3][0] = bb_color[0] & pawnAtt[1];             masks[3][1] = bb_color[1] & pawnAtt[0];             tType[3] = 0;
            masks[4][0] = bb_color[0] & minorAtt[1];            masks[4][1] = bb_color[1] & minorAtt[0];            tType[4] = 1;
            masks[5][0] = bb_color[0] & majorAtt[1];            masks[5][1] = bb_color[1] & majorAtt[0];            tType[5] = 2;
            masks[6][0] = bb_color[0] & anyAtt[1] & (minorAtt[0] | majorAtt[0]);
            masks[6][1] = bb_color[1] & anyAtt[0] & (minorAtt[1] | majorAtt[1]);
            tType[6] = 6;
            masks[7][0] = bb_color[0] & pawnAtt[0];             masks[7][1] = bb_color[1] & pawnAtt[1];             tType[7] = 5;
        }
        int tCnt = 0;
        for (int pIdx = 0; pIdx < nChan && tCnt < 32; ++pIdx) {
            int tt = tType[pIdx];
            for (int c = 0; c < 2 && tCnt < 32; ++c) {
                unsigned long long m = masks[pIdx][c];
                while (m && tCnt < 32) {
                    int sq = __ffsll(m) - 1;
                    m &= m - 1;
                    int pt = (int)pt_on_sq[sq];
                    w_dst[tCnt] = ((tt * 2 + (c == 0 ? 0 : 1)) * 6 + pt) * 64 + (sq ^ orientW);
                    b_dst[tCnt] = ((tt * 2 + (c == 1 ? 0 : 1)) * 6 + pt) * 64 + (sq ^ orientB);
                    ++tCnt;
                }
            }
        }
        for (int i = tCnt; i < 32; ++i) {
            w_dst[i] = -1;
            b_dst[i] = -1;
        }
    }

    }
    """
    mod = cupy.RawModule(code=code)
    return (
        cupy.asarray,
        mod.get_function("decode_views_kernel"),
        mod.get_function("clip_factorized_kernel"),
        mod.get_function("sparse_ft_pw_fwd_v2"),
        mod.get_function("sparse_ft_pw_bwd_v2"),
        mod.get_function("decode_threats_kernel"),
    )


def decode_views_cuda(occ, pcs, white, bucket_lut_i32, mirror, out_buckets):
    """Single-kernel bitboard decode + horizontal mirror + king buckets + output buckets.
    Returns (feats_2n [2*N, 32] int32, ob [N] int64 or None)."""
    view, dec_fn, _, _, _, _ = fast_nnue_kernels()
    N = occ.shape[0]
    out_feats = torch.empty((2 * N, 32), dtype=torch.int32, device=occ.device)
    use_kb = 1 if bucket_lut_i32 is not None else 0
    use_mirror = 1 if (mirror or use_kb) else 0
    lut_ptr = view(bucket_lut_i32) if use_kb else np.uint64(0)
    if out_buckets > 1:
        out_ob = torch.empty((N,), dtype=torch.int64, device=occ.device)
        ob_ptr = view(out_ob)
    else:
        out_ob = None
        ob_ptr = np.uint64(0)
    grid = ((N + 255) // 256,)
    dec_fn(grid, (256,), (
        view(occ.contiguous()), view(pcs.contiguous()), view(white.contiguous()),
        lut_ptr, view(out_feats), ob_ptr, N, use_mirror, use_kb, out_buckets
    ))
    return out_feats, out_ob


def decode_threats_cuda(occ, pcs, white, threat_vocab=3072):
    """Compute leaf-only Attack/Hanging-Piece threat features [2*N, 32] int32 on GPU."""
    view, _, _, _, _, thr_fn = fast_nnue_kernels()
    N = occ.shape[0]
    out_tfeats = torch.empty((2 * N, 32), dtype=torch.int32, device=occ.device)
    grid = ((N + 255) // 256,)
    thr_fn(grid, (256,), (
        view(occ.contiguous()), view(pcs.contiguous()), view(white.contiguous()),
        view(out_tfeats), N, 8 if threat_vocab == 6144 else 4
    ))
    return out_tfeats


class SparseFTPairwise(torch.autograd.Function):
    """Vectorized float4 + FP16-preout + 16-row bias-reduced sparse FT + pairwise clipped multiply."""

    @staticmethod
    def forward(ctx, feats, weight, bias):
        view, _, _, fwd, _, _ = fast_nnue_kernels()
        N = feats.shape[0]
        H = weight.shape[1]
        assert H % 8 == 0, "SparseFTPairwise requires H divisible by 8"
        H4 = H // 4
        halfH = H // 2
        halfH4 = halfH // 4
        pre = torch.empty((N, H), dtype=torch.float16, device=weight.device)
        act = torch.empty((N, halfH), dtype=weight.dtype, device=weight.device)
        grid = ((N + 3) // 4, (halfH4 + 255) // 256)
        fwd(grid, (256,), (view(feats.contiguous()), view(weight.detach().contiguous()),
                           view(bias.detach().contiguous()), view(pre), view(act), N, H4))
        ctx.save_for_backward(feats, pre)
        ctx.weight_shape = weight.shape
        return act

    @staticmethod
    def backward(ctx, grad_act):
        view, _, _, _, bwd, _ = fast_nnue_kernels()
        feats, pre = ctx.saved_tensors
        N = feats.shape[0]
        V, H = ctx.weight_shape
        halfH4 = (H // 2) // 4
        gw = torch.zeros((V, H), dtype=grad_act.dtype, device=grad_act.device)
        gb = torch.zeros((H,), dtype=grad_act.dtype, device=grad_act.device)
        grid = ((N + 15) // 16, (halfH4 + 255) // 256)
        bwd(grid, (256,), (view(feats.contiguous()), view(pre), view(grad_act.detach().contiguous()),
                           view(gw), view(gb), N, H))
        return None, gw, gb

def training_blocks(items, args, epoch, read_shard, on_gpu, prefetch, device):
    """Reproduce the CSNT curriculum's per-shard slices and per-chunk CUDA shuffle.

    File reads, host-to-device copies and training run concurrently. Record each copy event
    and mark its tensors on the consumer stream before releasing their producer references.
    """
    block = 256 * args.batch
    copy_stream = torch.cuda.Stream(device=device)
    compute_stream = torch.cuda.current_stream(device)
    gpu_rng = torch.Generator(device=device)
    order = np.random.default_rng([args.seed, epoch]).permutation(len(items))

    def read_group():
        def load_training(i):
            return read_shard(*items[i], val=False)

        with ThreadPoolExecutor(max_workers=3) as pool:
            for start in range(0, len(order), args.group):
                yield list(pool.map(load_training, order[start:start + args.group]))

    def upload():
        for group_index, parts in enumerate(prefetch(read_group())):
            rows = sum(len(part["white"]) for part in parts)
            chunks = (rows + block - 1) // block
            for k in range(chunks):
                slices = []
                for part in parts:
                    n = len(part["white"])
                    slices.append(slice(k * n // chunks, (k + 1) * n // chunks))
                columns = {key: np.concatenate([part[key][sl] for part, sl in zip(parts, slices)])
                           for key in parts[0]}
                if not len(columns["white"]):
                    continue
                with torch.cuda.stream(copy_stream):
                    rows_on_gpu = on_gpu(columns)
                    ready = copy_stream.record_event()
                log_progress = (k + 1 == chunks and
                                ((group_index + 1) % 4 == 0 or (group_index + 1) * args.group >= len(items)))
                yield rows_on_gpu, ready, log_progress

    for chunk_index, (rows_on_gpu, ready, log_progress) in enumerate(prefetch(upload())):
        compute_stream.wait_event(ready)
        for tensor in rows_on_gpu:
            tensor.record_stream(compute_stream)
        gpu_rng.manual_seed(args.seed * 1000003 + epoch * 1009 + chunk_index)
        permutation = torch.randperm(len(rows_on_gpu[0]), device=device, generator=gpu_rng)
        yield [tensor.index_select(0, permutation) for tensor in rows_on_gpu], log_progress
