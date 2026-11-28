#define _GNU_SOURCE
#include "shipper.h"

#include <ctype.h>
#include <errno.h>
#include <limits.h>
#include <spawn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>

#define SHIP_MAX_ARGS 32

/*
 * The tag Core's Fluent Bit routes on (core/fluent-bit/fluent-bit.conf). Its
 * HTTP input takes the tag from the URL path, so the path must be exactly
 * "/" FLUENT_BIT_TAG. Same value as FLUENT_BIT_TAG in exporter/sr2es.py.
 */
#define FLUENT_BIT_TAG "wiresploit.events"

/* Longest node.conf line read; a longer one is skipped whole. */
#define CONFIG_LINE_MAX 2047

static char *trim(char *text)
{
    char *end;

    while (*text == ' ' || *text == '\t' || *text == '\r' || *text == '\n')
        text++;
    end = text + strlen(text);
    while (end > text && (end[-1] == ' ' || end[-1] == '\t' ||
                          end[-1] == '\r' || end[-1] == '\n'))
        *--end = '\0';
    return text;
}

/* True when the line's key is FLUENT_BIT_URL. Sets *value to what follows. */
static bool is_url_line(char *line, char **value)
{
    char *key = trim(line);
    char *equals;

    if (!*key || *key == '#')
        return false;
    equals = strchr(key, '=');
    if (!equals)
        return false;
    *equals = '\0';
    *value = equals + 1;
    return strcmp(trim(key), "FLUENT_BIT_URL") == 0;
}

int shipper_config_url(const char *path, char *url, size_t size)
{
    FILE *file;
    char *line = NULL;
    size_t capacity = 0;
    ssize_t length;
    int found = 0;

    file = fopen(path, "r");
    if (!file)
        return 0;
    /* Keep scanning: the last FLUENT_BIT_URL line wins, as in node_config.py
       and scripts/lib/config.sh. */
    while ((length = getline(&line, &capacity, file)) >= 0) {
        char *value;
        size_t value_len;

        if ((size_t)length > CONFIG_LINE_MAX || strlen(line) != (size_t)length) {
            /* Too long, or holds a NUL: skip it whole. If it set the URL,
               the URL cannot fit, so report that rather than an older one. */
            if (is_url_line(line, &value))
                found = -1;
            continue;
        }
        if (!is_url_line(line, &value))
            continue;
        value = trim(value);
        value_len = strlen(value);
        if (value_len >= 2 &&
            ((value[0] == '\'' && value[value_len - 1] == '\'') ||
             (value[0] == '"' && value[value_len - 1] == '"'))) {
            value[value_len - 1] = '\0';
            value++;
        }
        value = trim(value);
        if ((size_t)snprintf(url, size, "%s", value) >= size) {
            url[0] = '\0';
            found = -1;
        } else {
            found = 1;
        }
    }
    free(line);
    fclose(file);
    if (found != 1)
        url[0] = '\0';
    return found;
}

/*
 * Read FLUENT_BIT_URL from the Node root next to the running binary: the
 * nearest folder above it that holds node.conf.example. Returns as
 * shipper_config_url() does.
 */
static int config_fluent_bit_url(char *url, size_t size)
{
    char exe[PATH_MAX], root[PATH_MAX], marker[PATH_MAX], config[PATH_MAX];
    ssize_t length;
    char *slash;

    length = readlink("/proc/self/exe", exe, sizeof(exe) - 1);
    if (length <= 0 || (size_t)length >= sizeof(exe) - 1)
        return 0;
    exe[length] = '\0';
    slash = strrchr(exe, '/');
    if (!slash)
        return 0;
    *slash = '\0';
    snprintf(root, sizeof(root), "%s", exe);

    while (true) {
        if ((size_t)snprintf(marker, sizeof(marker), "%s/node.conf.example", root) >=
            sizeof(marker))
            return 0;
        if (access(marker, R_OK) == 0)
            break;
        slash = strrchr(root, '/');
        if (!slash || slash == root)
            return 0;
        *slash = '\0';
    }

    if ((size_t)snprintf(config, sizeof(config), "%s/node.conf", root) >= sizeof(config))
        return 0;
    return shipper_config_url(config, url, size);
}

/*
 * Resolve the URL once, outside the capture hot path. Returns 1 when a URL is
 * configured, 0 when none is, and -1 when it does not fit s->fluent_bit_url.
 */
static int resolve_fluent_bit_url(shipper_t *s)
{
    const char *configured = s->opts->fluent_bit_url;
    int found;

    if (configured) {
        if (!configured[0])
            return 0;
    } else {
        configured = getenv("FLUENT_BIT_URL");
        if (!configured || !configured[0]) {
            found = config_fluent_bit_url(s->fluent_bit_url,
                                          sizeof(s->fluent_bit_url));
            if (found == 1 && !s->fluent_bit_url[0])
                return 0;
            return found;
        }
    }
    if ((size_t)snprintf(s->fluent_bit_url, sizeof(s->fluent_bit_url), "%s",
                         configured) >= sizeof(s->fluent_bit_url)) {
        s->fluent_bit_url[0] = '\0';
        return -1;
    }
    return 1;
}

bool shipper_url_is_usable(const char *url)
{
    const char *host, *end, *p;
    unsigned long port = 0;
    int digits = 0;

    if (!strncmp(url, "http://", 7))
        host = url + 7;
    else if (!strncmp(url, "https://", 8))
        host = url + 8;
    else
        return false;
    for (p = url; *p; p++)
        if (isspace((unsigned char)*p) || *p == '<' || *p == '>')
            return false;
    end = host + strcspn(host, "/?#");
    if (memchr(host, '@', (size_t)(end - host)))
        return false;           /* credentials, which sr2es refuses */
    if (*host == '[') {
        p = memchr(host, ']', (size_t)(end - host));
        if (!p || p == host + 1)
            return false;
        p++;
    } else {
        for (p = host; p < end && *p != ':'; p++)
            ;
        if (p == host)
            return false;       /* empty host */
    }
    if (p < end) {
        if (*p++ != ':')
            return false;
        for (; p < end; p++, digits++) {
            if (!isdigit((unsigned char)*p) || digits >= 5)
                return false;
            port = port * 10 + (unsigned long)(*p - '0');
        }
        if (digits && (port < 1 || port > 65535))
            return false;
    }
    return true;
}

/*
 * Fluent Bit's HTTP input takes the record tag from the URL path, and Core
 * routes on exactly FLUENT_BIT_TAG. Any other path (none, "/", a typo, a
 * trailing slash, an extra segment) gets a tag no output matches: Fluent Bit
 * answers 201 and drops the event, and sr2es would then delete the burst.
 * Called once from shipper_init(), never from the capture path.
 */
bool shipper_url_has_wiresploit_tag(const char *url)
{
    const char *p = strstr(url, "://");

    p = p ? p + 3 : url;
    p = strchr(p, '/');
    return p && strcmp(p, "/" FLUENT_BIT_TAG) == 0;
}

extern char **environ;

static bool is_executable(const char *path)
{
    struct stat st;

    return stat(path, &st) == 0 && S_ISREG(st.st_mode) && access(path, X_OK) == 0;
}

/*
 * CMake copies sr2es.py next to pi5la in the build directory and installs it as
 * bin/sr2es, so look beside this binary first and fall back to PATH.
 */
static int resolve_script(shipper_t *s)
{
    char exe[400];              /* smaller than s->script, so appending fits */
    ssize_t n;
    char *slash;

    if (s->opts->sr2es_path) {
        if (!is_executable(s->opts->sr2es_path)) {
            fprintf(stderr, "shipper: %s is not executable\n", s->opts->sr2es_path);
            return -1;
        }
        snprintf(s->script, sizeof(s->script), "%s", s->opts->sr2es_path);
        return 0;
    }

    n = readlink("/proc/self/exe", exe, sizeof(exe) - 1);
    if (n > 0) {
        exe[n] = '\0';
        slash = strrchr(exe, '/');
        if (slash) {
            *slash = '\0';
            snprintf(s->script, sizeof(s->script), "%s/sr2es.py", exe);
            if (is_executable(s->script))
                return 0;
            snprintf(s->script, sizeof(s->script), "%s/sr2es", exe);
            if (is_executable(s->script))
                return 0;
        }
    }

    /* Let execvp search PATH. */
    snprintf(s->script, sizeof(s->script), "sr2es");
    return 0;
}

int shipper_init(shipper_t *s, const record_opts_t *opts, record_stats_t *stats,
                 unsigned base_gpio)
{
    int found;

    memset(s, 0, sizeof(*s));
    s->opts = opts;
    s->base_gpio = base_gpio;
    if (stats) {
        s->spawned = &stats->shipped;
        s->deferred = &stats->ship_deferred;
    }

    if (!opts->monitor_dir)
        return 0;
    found = resolve_fluent_bit_url(s);
    if (found == 0) {
        fprintf(stderr, "shipper: FLUENT_BIT_URL is not configured; bursts will stay on disk\n");
        return 0;
    }
    if (found < 0) {
        fprintf(stderr, "shipper: FLUENT_BIT_URL is longer than %zu bytes; "
                        "bursts will stay on disk\n", sizeof(s->fluent_bit_url) - 1);
        return 0;
    }
    if (!shipper_url_is_usable(s->fluent_bit_url)) {
        fprintf(stderr, "shipper: FLUENT_BIT_URL must be an http:// or https:// URL "
                        "with a host, no credentials and no spaces; bursts will stay "
                        "on disk\n");
        return 0;
    }
    if (!shipper_url_has_wiresploit_tag(s->fluent_bit_url)) {
        fprintf(stderr, "shipper: FLUENT_BIT_URL must end with /" FLUENT_BIT_TAG
                        ", the tag Core's Fluent Bit routes on, for example "
                        "http://<core-host>:9880/" FLUENT_BIT_TAG
                        "; bursts will stay on disk\n");
        return 0;
    }
    if (resolve_script(s))
        return -1;

    snprintf(s->dir, sizeof(s->dir), "%s", opts->monitor_dir);
    s->enabled = true;
    fprintf(stderr, "forwarding each burst with %s -> Fluent Bit %s\n",
            s->script, s->fluent_bit_url);
    return 0;
}

/* Reaps the child if it has finished. Returns true when one is still running. */
static bool child_busy(shipper_t *s)
{
    int status;
    pid_t done;

    if (!s->child)
        return false;
    done = waitpid(s->child, &status, WNOHANG);
    if (done == 0)
        return true;
    if (done < 0 && errno != ECHILD)
        return true;
    if (done > 0 && WIFEXITED(status) && WEXITSTATUS(status))
        fprintf(stderr, "shipper: sr2es exited %d; the burst stays on disk for a retry\n",
                WEXITSTATUS(status));
    s->child = 0;
    return false;
}

static void add_arg(const char **argv, int *n, const char *a)
{
    if (*n < SHIP_MAX_ARGS - 1)
        argv[(*n)++] = a;
}

static void add_pair(const char **argv, int *n, const char *flag, const char *value)
{
    if (value && value[0]) {
        add_arg(argv, n, flag);
        add_arg(argv, n, value);
    }
}

static void spawn(shipper_t *s)
{
    const record_opts_t *o = s->opts;
    const char *argv[SHIP_MAX_ARGS];
    char channel[16], baud[16], gpio[16];
    posix_spawn_file_actions_t fa;
    posix_spawnattr_t attr;
    pid_t pid;
    int n = 0, ret;

    argv[n++] = s->script;
    add_arg(argv, &n, "--ship");
    add_arg(argv, &n, s->dir);
    add_pair(argv, &n, "--protocol", o->protocol);
    add_pair(argv, &n, "--fluent-bit-url", s->fluent_bit_url);
    add_pair(argv, &n, "--uart-type", o->uart_type);
    add_pair(argv, &n, "--port", o->port);
    snprintf(gpio, sizeof(gpio), "%u", s->base_gpio);
    add_pair(argv, &n, "--base-gpio", gpio);
    if (o->decode_channel >= 0) {
        snprintf(channel, sizeof(channel), "%d", o->decode_channel);
        add_pair(argv, &n, "--channel", channel);
    }
    if (o->baud > 0) {
        snprintf(baud, sizeof(baud), "%u", o->baud);
        add_pair(argv, &n, "--baud", baud);
    }
    argv[n] = NULL;
    posix_spawn_file_actions_init(&fa);
    posix_spawnattr_init(&attr);
#ifdef POSIX_SPAWN_SETSID
    /* Its own session, so Ctrl-C on pi5la cannot kill a request in flight. */
    posix_spawnattr_setflags(&attr, POSIX_SPAWN_SETSID);
#endif
#if defined(__GLIBC__) && defined(__GLIBC_PREREQ)
#if __GLIBC_PREREQ(2, 34)
    /* Don't hand /dev/pio0 to a child that outlives us. */
    posix_spawn_file_actions_addclosefrom_np(&fa, 3);
#endif
#endif

    ret = posix_spawnp(&pid, s->script, &fa, &attr, (char *const *)argv, environ);
    posix_spawn_file_actions_destroy(&fa);
    posix_spawnattr_destroy(&attr);

    if (ret) {
        fprintf(stderr, "shipper: cannot run %s: %s\n", s->script, strerror(ret));
        return;
    }
    s->child = pid;
    if (s->spawned)
        (*s->spawned)++;
}

void shipper_notify(shipper_t *s)
{
    if (!s->enabled)
        return;
    if (child_busy(s)) {
        /* Backpressure: leave it on disk and let the running sweep, or the
           next one, find it. */
        if (s->deferred)
            (*s->deferred)++;
        return;
    }
    spawn(s);
}

void shipper_finish(shipper_t *s)
{
    int status;

    if (!s->enabled)
        return;
    if (s->child) {
        waitpid(s->child, &status, 0);
        s->child = 0;
    }
    /* One last sweep, waited for: the burst that closed at teardown has not
       been shipped by anyone yet. */
    spawn(s);
    if (s->child) {
        waitpid(s->child, &status, 0);
        s->child = 0;
    }
}
