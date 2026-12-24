#include <stdio.h>

int main(void) {
    FILE *in = fopen("/data/input", "r")
    int n;
    fscanf(in, "%d", &n);
    printf("%d 0\n", n);
}
