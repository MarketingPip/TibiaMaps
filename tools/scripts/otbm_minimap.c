/* OTBM minimap tile extractor for make_previews_v2.py.
 *
 * Reads an .otbm file, writes one 8-byte record per tile
 * (z u8, x u16 LE, y u16 LE, r, g, b) with the tile's minimap colour:
 * topmost coloured item wins, tier rank 2 (always-on-top coloured:
 * walls/trees/mountains/roofs/stairs) > 1 (ground) > 3 (other
 * coloured: holes/borders), last item wins within a tier. This
 * mirrors OTClient Tile::getMinimapColorByte. Tiles with items but
 * no known colour render grey (unknown items counted).
 *
 * Usage: otbm_minimap <lookup.bin> <in.otbm> <out.records>
 * lookup.bin: int32 color[65536] (packed rgb or -1),
 *             uint8 rank[65536], uint8 known[65536]
 * Stats are printed to stdout as one JSON line.
 * Format verified against TFS fileloader/iomap (see make_previews.py).
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>

#define NODE_TILE_AREA 4
#define NODE_TILE 5
#define NODE_ITEM 6
#define NODE_HOUSETILE 14

static int32_t color_tab[65536];
static uint8_t rank_tab[65536];
static uint8_t known_tab[65536];

typedef struct {
    uint8_t type;
    size_t props_start;
    size_t props_end; /* 0 = not finalised */
    /* tile area */
    int bx, by, z, area_valid;
    /* tile */
    int rank;
    int32_t packed;
    int any_item, any_unknown;
} Frame;

static uint8_t *data;
static FILE *stats_out;
static size_t data_len;

static int read_escaped_u16(size_t pos) {
    int b0 = data[pos];
    if (b0 == 0xFD) { b0 = data[pos + 1]; pos++; }
    int b1 = data[pos + 1];
    if (b1 == 0xFD) b1 = data[pos + 2];
    return b0 | (b1 << 8);
}

/* read n unescaped bytes from pos into out */
static void read_escaped(size_t pos, uint8_t *out, int n) {
    int got = 0;
    size_t i = pos;
    while (got < n && i < data_len) {
        if (data[i] == 0xFD) i++;
        out[got++] = data[i++];
    }
}

int main(int argc, char **argv) {
    stats_out = stdout;
    if (argc != 4) { fprintf(stderr, "usage: %s lookup in out\n", argv[0]); return 2; }
    FILE *lf = fopen(argv[1], "rb");
    if (!lf) { perror("lookup"); return 2; }
    if (fread(color_tab, 4, 65536, lf) != 65536 ||
        fread(rank_tab, 1, 65536, lf) != 65536 ||
        fread(known_tab, 1, 65536, lf) != 65536) {
        fprintf(stderr, "bad lookup file\n"); return 2;
    }
    fclose(lf);

    if (strcmp(argv[2], "-") == 0) {
        size_t cap = 1 << 24;
        data = malloc(cap);
        data_len = 0;
        size_t n;
        while ((n = fread(data + data_len, 1, cap - data_len, stdin)) > 0) {
            data_len += n;
            if (data_len == cap) { cap *= 2; data = realloc(data, cap); }
        }
    } else {
        FILE *inf = fopen(argv[2], "rb");
        if (!inf) { perror("input"); return 2; }
        fseek(inf, 0, SEEK_END);
        long sz = ftell(inf);
        fseek(inf, 0, SEEK_SET);
        data = malloc(sz > 0 ? sz : 1);
        data_len = fread(data, 1, sz, inf);
        fclose(inf);
    }
    if (data_len < 8 || (memcmp(data, "OTBM", 4) != 0 &&
                         memcmp(data, "\0\0\0\0", 4) != 0)) {
        fprintf(stats_out, "{\"error\": \"not an OTBM file (bad identifier)\"}\n");
        return 1;
    }
    FILE *out;
    if (strcmp(argv[3], "-") == 0) { out = stdout; stats_out = stderr; }
    else {
        out = fopen(argv[3], "wb");
        if (!out) { perror("output"); return 2; }
    }

    Frame stack[64];
    int depth = 0;
    long tiles = 0, unknown = 0;
    long floor_counts[256] = {0};
    int header_found = 0;
    unsigned version = 0, width = 0, height = 0;
    int truncated = 0;
    size_t skip_pos = (size_t)-1;

    uint8_t rec_buf[1 << 20];
    size_t rec_len = 0;

    for (size_t pos = 4; pos < data_len; pos++) {
        uint8_t byte = data[pos];
        if (byte != 0xFD && byte != 0xFE && byte != 0xFF) continue;
        if (pos == skip_pos) continue;
        if (byte == 0xFD) { skip_pos = pos + 1; continue; }
        if (byte == 0xFE) {
            if (depth > 0) {
                Frame *top = &stack[depth - 1];
                if (top->props_end == 0) {
                    top->props_end = pos;
                    if (top->type == NODE_TILE_AREA) {
                        uint8_t raw[5];
                        read_escaped(top->props_start, raw, 5);
                        top->bx = raw[0] | (raw[1] << 8);
                        top->by = raw[2] | (raw[3] << 8);
                        top->z = raw[4];
                        top->area_valid = 1;
                    } else if (depth == 1 && !header_found) {
                        uint8_t raw[16];
                        read_escaped(top->props_start, raw, 16);
                        memcpy(&version, raw, 4);
                        width = raw[4] | (raw[5] << 8);
                        height = raw[6] | (raw[7] << 8);
                        header_found = 1;
                    }
                }
            }
            if (depth >= 64) { truncated = 1; break; }
            Frame *f = &stack[depth++];
            memset(f, 0, sizeof(*f));
            f->type = data[pos + 1];
            f->props_start = pos + 2;
            f->packed = -1;
            pos++; /* skip type byte (loop adds one more) */
        } else { /* 0xFF */
            if (depth == 0) break;
            Frame fr = stack[--depth];
            if (fr.props_end == 0) fr.props_end = pos;
            if (depth == 0) {
                if (!header_found) {
                    uint8_t raw[16];
                    read_escaped(fr.props_start, raw, 16);
                    memcpy(&version, raw, 4);
                    width = raw[4] | (raw[5] << 8);
                    height = raw[6] | (raw[7] << 8);
                    header_found = 1;
                }
                break;
            }
            if (fr.type == NODE_ITEM) {
                Frame *parent = &stack[depth - 1];
                if ((parent->type == NODE_TILE ||
                     parent->type == NODE_HOUSETILE) &&
                    fr.props_end - fr.props_start >= 2) {
                    int iid = read_escaped_u16(fr.props_start);
                    parent->any_item = 1;
                    if (!known_tab[iid]) parent->any_unknown = 1;
                    int r = rank_tab[iid];
                    if (r && r >= parent->rank) {
                        parent->rank = r;
                        parent->packed = color_tab[iid];
                    }
                }
            } else if (fr.type == NODE_TILE || fr.type == NODE_HOUSETILE) {
                Frame *parent = &stack[depth - 1];
                if (parent->type != NODE_TILE_AREA || !parent->area_valid)
                    continue;
                if (fr.props_end - fr.props_start < 2) continue;
                size_t ps = fr.props_start;
                int ox = data[ps];
                if (ox == 0xFD) { ox = data[ps + 1]; ps++; }
                int oy = data[ps + 1];
                if (oy == 0xFD) oy = data[ps + 2];
                int x = parent->bx + ox;
                int y = parent->by + oy;
                int z = parent->z;
                tiles++;
                int rank = fr.rank;
                int32_t packed = fr.packed;
                int any_item = fr.any_item, any_unknown = fr.any_unknown;
                /* inline ITEM attribute in tile props (rare) */
                size_t plen = fr.props_end - fr.props_start;
                size_t hdr = fr.type == NODE_HOUSETILE ? 6 : 2;
                if (plen > hdr) {
                    uint8_t *props = malloc(plen);
                    size_t got = 0;
                    for (size_t i = fr.props_start;
                         i < fr.props_end && got < plen; i++) {
                        if (data[i] == 0xFD) i++;
                        if (i < fr.props_end) props[got++] = data[i];
                    }
                    size_t off = hdr;
                    while (off < got) {
                        int attr = props[off++];
                        if (attr == 3) { /* TILE_FLAGS */
                            if (off + 4 > got) break;
                            uint32_t flags;
                            memcpy(&flags, props + off, 4);
                            off += 4;
                            if (flags & 0x40) {
                                while (off + 4 <= got) {
                                    uint32_t zid;
                                    memcpy(&zid, props + off, 4);
                                    off += 4;
                                    if (zid == 0) break;
                                }
                            }
                        } else if (attr == 9) { /* ITEM inline */
                            if (off + 2 > got) break;
                            int iid = props[off] | (props[off + 1] << 8);
                            any_item = 1;
                            if (!known_tab[iid]) any_unknown = 1;
                            int r = rank_tab[iid];
                            if (r && r < 2) r = 2; /* inline = ground */
                            if (r && r >= rank) {
                                rank = r;
                                packed = color_tab[iid];
                            }
                            break;
                        } else break;
                    }
                    free(props);
                }
                if (packed < 0) {
                    /* No coloured item: unknown-era tiles render
                     * grey; known colourless/placeholder tiles are
                     * void and take the background fill. */
                    if (!any_unknown) continue;
                    packed = (96 << 16) | (96 << 8) | 96;
                    unknown++;
                }
                uint8_t *r = rec_buf + rec_len;
                r[0] = z;
                r[1] = x & 0xFF; r[2] = (x >> 8) & 0xFF;
                r[3] = y & 0xFF; r[4] = (y >> 8) & 0xFF;
                r[5] = (packed >> 16) & 0xFF;
                r[6] = (packed >> 8) & 0xFF;
                r[7] = packed & 0xFF;
                rec_len += 8;
                if (rec_len >= sizeof(rec_buf)) {
                    fwrite(rec_buf, 1, rec_len, out);
                    rec_len = 0;
                }
                floor_counts[z & 0xFF]++;
            }
        }
    }
    if (rec_len) fwrite(rec_buf, 1, rec_len, out);
    fclose(out);
    if (depth > 0) truncated = 1;
    if (!header_found) {
        fprintf(stats_out, "{\"error\": \"no root node / header found\"}\n");
        return 1;
    }
    if (!(version == 0 || version == 1 || version == 2 || version == 3 ||
          version == 4 || version == 1337)) {
        fprintf(stats_out, "{\"error\": \"unsupported OTBM version %u\"}\n", version);
        return 1;
    }
    long total = 0;
    for (int i = 0; i < 256; i++) total += floor_counts[i];
    if (total == 0) {
        fprintf(stats_out, "{\"error\": \"no tiles found\"}\n");
        return 1;
    }
    fprintf(stats_out, "{\"version\": %u, \"width\": %u, \"height\": %u, "
           "\"tiles\": %ld, \"unknown\": %ld, \"truncated\": %s, "
           "\"floors\": {", version, width, height, tiles, unknown,
           truncated ? "true" : "false");
    int first = 1;
    for (int i = 0; i < 256; i++) {
        if (!floor_counts[i]) continue;
        fprintf(stats_out, "%s\"%d\": %ld", first ? "" : ", ", i, floor_counts[i]);
        first = 0;
    }
    fprintf(stats_out, "}}\n");
    return 0;
}
