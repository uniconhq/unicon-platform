/* Looks through every post for the next one not covered, once for each board. */
#include <stdio.h>
#include <stdlib.h>

int main(void) {
    FILE *in = fopen("/data/input", "r");
    int n, boards = 0;
    long l, end = -1;
    if (!in || fscanf(in, "%d %ld", &n, &l) != 2) return 1;
    volatile long *post = malloc(n * sizeof *post);
    for (int i = 0; i < n; i++) {
        long at;
        if (fscanf(in, "%ld", &at) != 1) return 1;
        post[i] = at;
    }
    for (;;) {
        long next = -1;
        for (int i = 0; i < n; i++) if (post[i] > end && (next < 0 || post[i] < next)) next = post[i];
        if (next < 0) break;
        boards++;
        end = next + l;
    }
    printf("%d\n", boards);
    return 0;
}
