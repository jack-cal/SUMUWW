/* SUMUWW's length-checked ABI around upstream ML-DSA-65 and ML-KEM-768.
 * Fresh key/encapsulation/signing randomness is supplied by the caller's OS RNG.
 * No process-global RNG state, fallback algorithm, or test RNG is used.
 */
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include "mldsa_native.h"
#include "mlkem_native.h"

#if defined(_WIN32)
#define SMW_EXPORT __declspec(dllexport)
#else
#define SMW_EXPORT __attribute__((visibility("default")))
#endif

static void wipe(void *p, size_t n) {
    volatile unsigned char *v = (volatile unsigned char *)p;
    while (n--) { *v++ = 0; }
}
static int valid(const void *p, size_t n, size_t expected) {
    return p != NULL && n == expected;
}

SMW_EXPORT int smw_pq_abi(void) { return 1; }

SMW_EXPORT int smw_dsa_public(const uint8_t *seed, size_t seedlen,
                              uint8_t *pk, size_t pklen) {
    uint8_t sk[MLDSA65_SECRETKEYBYTES];
    int rc;
    if (!valid(seed,seedlen,32) || !valid(pk,pklen,1952)) { return -100; }
    rc = smw_mldsa65_keypair_internal(pk, sk, seed);
    wipe(sk, sizeof(sk));
    return rc;
}

SMW_EXPORT int smw_dsa_sign(const uint8_t *seed, size_t seedlen,
                            const uint8_t *msg, size_t msglen,
                            const uint8_t *ctx, size_t ctxlen,
                            const uint8_t *rnd, size_t rndlen,
                            uint8_t *sig, size_t siglen) {
    uint8_t sk[MLDSA65_SECRETKEYBYTES], pk[MLDSA65_PUBLICKEYBYTES];
    uint8_t prefix[257];
    int rc;
    if (!valid(seed,seedlen,32) || !valid(rnd,rndlen,32) ||
        !valid(sig,siglen,3309) || (!msg && msglen) || (!ctx && ctxlen) || ctxlen>255) { return -100; }
    rc = smw_mldsa65_keypair_internal(pk,sk,seed);
    prefix[0]=0; prefix[1]=(uint8_t)ctxlen;
    if(ctxlen) { memcpy(prefix+2,ctx,ctxlen); }
    if(rc==0) { rc=smw_mldsa65_signature_internal(sig,msg,msglen,prefix,ctxlen+2,rnd,sk,0); }
    wipe(sk,sizeof(sk)); wipe(pk,sizeof(pk)); wipe(prefix,sizeof(prefix));
    return rc;
}

SMW_EXPORT int smw_dsa_verify(const uint8_t *pk, size_t pklen,
                              const uint8_t *sig, size_t siglen,
                              const uint8_t *msg, size_t msglen,
                              const uint8_t *ctx, size_t ctxlen) {
    if (!valid(pk,pklen,1952) || !valid(sig,siglen,3309) || (!msg && msglen) ||
        (!ctx && ctxlen) || ctxlen>255) { return -100; }
    return smw_mldsa65_verify(sig,msg,msglen,ctx,ctxlen,pk);
}

SMW_EXPORT int smw_kem_public(const uint8_t *seed, size_t seedlen,
                              uint8_t *pk, size_t pklen) {
    uint8_t sk[MLKEM_SECRETKEYBYTES(768)];
    int rc;
    if (!valid(seed,seedlen,64) || !valid(pk,pklen,1184)) { return -100; }
    rc=smw_mlkem768_keypair_derand(pk,sk,seed);
    wipe(sk,sizeof(sk));
    return rc;
}

SMW_EXPORT int smw_kem_enc(const uint8_t *pk, size_t pklen,
                           const uint8_t *rnd, size_t rndlen,
                           uint8_t *ct, size_t ctlen, uint8_t *ss, size_t sslen) {
    if (!valid(pk,pklen,1184) || !valid(rnd,rndlen,32) ||
        !valid(ct,ctlen,1088) || !valid(ss,sslen,32)) { return -100; }
    return smw_mlkem768_enc_derand(ct,ss,pk,rnd);
}

SMW_EXPORT int smw_kem_dec(const uint8_t *seed, size_t seedlen,
                           const uint8_t *ct, size_t ctlen, uint8_t *ss, size_t sslen) {
    uint8_t sk[MLKEM_SECRETKEYBYTES(768)], pk[MLKEM_PUBLICKEYBYTES(768)];
    int rc;
    if (!valid(seed,seedlen,64) || !valid(ct,ctlen,1088) || !valid(ss,sslen,32)) { return -100; }
    rc=smw_mlkem768_keypair_derand(pk,sk,seed);
    if(rc==0) { rc=smw_mlkem768_dec(ss,ct,sk); }
    wipe(sk,sizeof(sk)); wipe(pk,sizeof(pk));
    return rc;
}
