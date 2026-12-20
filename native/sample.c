/*
 * Sample arm64 shared library for partial emulation.
 *
 * It deliberately uses a few libc functions (malloc/free/memcpy/strlen)
 * without linking libc, so the resulting .so has undefined symbols just
 * like a real Android .so. The host-side emulator supplies those symbols
 * as Python-implemented stubs.
 *
 * No NDK is needed to build this: -nostdlib plus our own declarations.
 */

typedef unsigned long size_t;

extern void *malloc(size_t size);
extern void free(void *ptr);
extern void *memcpy(void *dst, const void *src, size_t n);
extern size_t strlen(const char *s);

static const char kMagic[] = "unicorn";

/* A global pointer into .rodata: forces an R_AARCH64_RELATIVE relocation. */
const char *sample_magic_ptr = kMagic;

/* .bss state: persists across calls within one emulator instance. */
static volatile unsigned int call_count;

int sample_add(int a, int b) {
    return a + b;
}

unsigned int sample_checksum(const unsigned char *data, unsigned int len) {
    /* FNV-1a 32-bit. Pure computation, no imports. */
    unsigned int hash = 2166136261u;
    for (unsigned int i = 0; i < len; i++) {
        hash ^= data[i];
        hash *= 16777619u;
    }
    return hash;
}

const char *sample_magic(void) {
    return sample_magic_ptr;
}

unsigned int sample_bump_counter(void) {
    return ++call_count;
}

/*
 * XOR each byte with the magic string, then reverse the buffer.
 * Uses malloc/memcpy/strlen/free so the emulator's import stubs run.
 * Returns the number of bytes written, or -1 on error.
 */
int sample_transform(const unsigned char *in, unsigned int len,
                     unsigned char *out, unsigned int cap) {
    if (in == 0 || out == 0 || cap < len) {
        return -1;
    }
    if (len == 0) {
        return 0;
    }
    unsigned char *tmp = (unsigned char *)malloc(len);
    if (tmp == 0) {
        return -1;
    }
    memcpy(tmp, in, len);
    size_t magic_len = strlen(kMagic);
    for (unsigned int i = 0; i < len; i++) {
        tmp[i] = (unsigned char)(tmp[i] ^ (unsigned char)kMagic[i % magic_len]);
    }
    for (unsigned int i = 0; i < len; i++) {
        out[i] = tmp[len - 1 - i];
    }
    free(tmp);
    return (int)len;
}
