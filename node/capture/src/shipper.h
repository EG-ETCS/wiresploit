/**
 * @file shipper.h
 * @brief Hand finished bursts to node/exporter/sr2es.py while capture continues.
 *
 * Monitor mode finalises a burst-NNNN.sr the moment a burst ends, but nothing
 * used to read it until the whole session was stopped, so a run that watches a
 * bus for hours delivered nothing until it was killed. This spawns a shipper
 * for each burst instead.
 *
 * Decoding and forwarding must never happen in the capture path: a piolib call
 * is a PCIe round trip and the DMA ring is only four periods deep, so a
 * sigrok-cli run or a stalled HTTP POST inside burst_close() would drop
 * samples. So the shipper is always a separate process, and never waited for
 * until the capture is over.
 *
 * At most one runs at a time. When a burst closes while one is still working,
 * nothing is queued in here: the burst simply stays on disk, and the next
 * shipper's sweep picks it up. Disk state is the queue, which also means a
 * crash loses nothing.
 */
#ifndef PI5LA_SHIPPER_H
#define PI5LA_SHIPPER_H

#include <stdbool.h>
#include <stddef.h>
#include <sys/types.h>

#include "record.h"

/** Shipper state. Set up with shipper_init(). */
typedef struct {
    /** False when FLUENT_BIT_URL is unset or unusable. */
    bool enabled;
    /** The recording options (URL, index, script path, labels). */
    const record_opts_t *opts;
    /** Resolved sr2es.py. */
    char script[512];
    /** Resolved Fluent Bit HTTP input URL. */
    char fluent_bit_url[1024];
    /** The monitor directory. */
    char dir[512];
    /** GPIO of channel 0, so sr2es names channels right. */
    unsigned base_gpio;
    /** Running shipper process; 0 when none is running. */
    pid_t child;
    /** Stats counter of bursts handed to a shipper; may be NULL. */
    unsigned *spawned;
    /** Stats counter of bursts left for a later sweep; may be NULL. */
    unsigned *deferred;
} shipper_t;

/**
 * Resolves sr2es.py and validates the options.
 *
 * A missing script is an error here, at startup, rather than a silent failure
 * once per burst. The URL precedence is command line, environment, then
 * node.conf. With no configured URL, a URL that does not fit the 1024-byte
 * buffer, or one that fails shipper_url_is_usable(), this prints one
 * warning, disables forwarding and returns 0. Any URL path is accepted: Core's
 * Fluent Bit takes the tag from it and does the routing.
 *
 * @param s         Shipper to initialise.
 * @param opts      Recording options; must outlive the shipper.
 * @param stats     Its shipped / ship_deferred counters are updated; may be NULL.
 * @param base_gpio GPIO of channel 0.
 * @return 0, or -1 on error (message on stderr).
 */
int shipper_init(shipper_t *s, const record_opts_t *opts, record_stats_t *stats,
                 unsigned base_gpio);

/**
 * Reads one setting from a node.conf file.
 *
 * The last line for @p key wins, as in node_config.py and
 * scripts/lib/config.sh. Matching outer quotes are removed. A line longer
 * than 2047 bytes, or one holding a NUL byte, is skipped whole; if its key is
 * @p key, the result is -1, since that value cannot fit.
 *
 * Call it at startup only: it reads the file.
 *
 * @param path Path of the node.conf file.
 * @param key  The setting's name, for example "DUT_ID".
 * @param buf  Receives the value; set to "" unless the result is 1.
 * @param size Size of @p buf in bytes.
 * @return 1 when found and it fits, 0 when the file or the key is missing,
 *         -1 when the last value for @p key does not fit in @p buf.
 */
int node_conf_value(const char *path, const char *key, char *buf, size_t size);

/**
 * Reads one setting from the node.conf of the Node this binary is in.
 *
 * The Node root is the nearest folder above the running binary that holds
 * node.conf.example. No Node root counts as a missing file.
 *
 * @param key  The setting's name.
 * @param buf  Receives the value; set to "" unless the result is 1.
 * @param size Size of @p buf in bytes.
 * @return As node_conf_value().
 */
int node_conf_lookup(const char *key, char *buf, size_t size);

/**
 * Reads FLUENT_BIT_URL from a node.conf file: node_conf_value() for that key.
 *
 * @param path Path of the node.conf file.
 * @param url  Receives the value; set to "" unless the result is 1.
 * @param size Size of @p url in bytes.
 * @return As node_conf_value().
 */
int shipper_config_url(const char *path, char *url, size_t size);

/**
 * Checks the parts of a Fluent Bit URL that sr2es.py also checks.
 *
 * pi5la refuses a URL here, at startup, that every sr2es run would reject, so
 * it never reports forwarding while each shipper run fails.
 *
 * @param url The URL.
 * @return True for an http:// or https:// URL with a non-empty host, no
 *         credentials, a port (if any) of 1 to 65535, and no whitespace,
 *         '<' or '>'.
 */
bool shipper_url_is_usable(const char *url);

/**
 * A burst just closed. Never blocks; failures warn and are not fatal.
 *
 * @param s Shipper.
 */
void shipper_notify(shipper_t *s);

/**
 * Capture is over: wait for the running shipper, then run one last sweep.
 *
 * The final sweep makes sure the final burst -- and anything an earlier sweep
 * deferred -- is not stranded. This one is waited for.
 *
 * @param s Shipper.
 */
void shipper_finish(shipper_t *s);

#endif
