#include <inttypes.h>
#include <stdio.h>

int main(void) {
    uint64_t steps, at = 1;
    FILE *in = fopen("/data/input", "r");
    if (fscanf(in, "%" SCNu64, &steps) != 1) return 1;
    while (steps--) at = at * 6364136223846793005u + 1442695040888963407u;
    printf("%" PRIu64 "\n", at);
}
