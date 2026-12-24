#include <stdio.h>

#define ADD(a, b) \
    ((a) + (b))

int main(void) {
    long sum = 0, number;
    FILE *in = fopen("/data/input", "r");
    while (fscanf(in, "%ld", &number) == 1) sum = ADD(sum, number);
    printf("%ld\r\n", sum);
}
