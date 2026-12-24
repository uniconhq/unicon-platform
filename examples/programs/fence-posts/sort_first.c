#include <stdio.h>
#include <stdlib.h>

static int by_place(const void *a, const void *b) {
    long x = *(const long *)a, y = *(const long *)b;
    return (x > y) - (x < y);
}

int main(void) {
    FILE *in = fopen("/data/input", "r");
    int n, boards = 0;
    long l, end = -1;
    if (!in || fscanf(in, "%d %ld", &n, &l) != 2) return 1;
    long *post = malloc(n * sizeof *post);
    for (int i = 0; i < n; i++) if (fscanf(in, "%ld", &post[i]) != 1) return 1;
    qsort(post, n, sizeof *post, by_place);
    for (int i = 0; i < n; i++) if (post[i] > end) boards++, end = post[i] + l;
    printf("%d\n", boards);
    return 0;
}
