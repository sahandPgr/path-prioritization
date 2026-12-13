/*
 * security_demo.c — synthetic target for the ASPP benchmark.
 *
 * security_check(x, y) reaches security_target() only when x == 0x1337.
 * The check happens AFTER a loop over 10 bits of y with independent nested
 * branches. Those branches cannot affect whether the target is reached, but
 * they multiply the state space for exploration strategies that do not
 * prioritize by distance to the target.
 *
 * The noise loop is deliberately in the same function as the security check:
 * CFGFast does not model call-return edges, so a separate noise function would
 * have no CFG path to the target and its blocks would score as "unreachable".
 *
 * Compile for Linux x86-64 (see README):
 *   gcc -O0 -g -fno-pie -no-pie -fno-inline -fno-stack-protector \
 *       -o binaries/security_demo binaries/security_demo.c
 */

#include <stdint.h>
#include <stdlib.h>

volatile uint32_t g_sink;

__attribute__((noinline, used))
void security_target(void)
{
    g_sink = 0xDEADBEEFu;
}

__attribute__((noinline, used))
int security_check(uint32_t x, uint32_t y)
{
    uint32_t acc = 0x12345678u;

    for (unsigned i = 0; i < 10; i++) {
        if ((y >> i) & 1u) {
            acc += (i * 2654435761u) ^ y;
            if ((y >> ((i + 3) % 10)) & 1u)
                acc ^= 0xA5A5A5A5u;
        } else {
            acc -= (i * 40503u) + 7u;
            if (((y >> ((i + 5) % 10)) & 1u) == 0u)
                acc ^= 0x5A5A5A5Au;
        }

        /* Branchless: branching on acc would make the state space explode in
         * a way that is hard for the solver, not a clean path-explosion demo. */
        acc ^= (acc & 0x80000000u);
    }

    g_sink ^= acc;

    if (x == 0x1337u) {
        security_target();
        return 1;
    }

    return 0;
}

int main(int argc, char **argv)
{
    uint32_t x = 0;
    uint32_t y = 0;

    if (argc > 1)
        x = (uint32_t)strtoul(argv[1], NULL, 0);
    if (argc > 2)
        y = (uint32_t)strtoul(argv[2], NULL, 0);

    return security_check(x, y);
}
