#include <gmp.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

int main(void) {
    unsigned long n;
    FILE *in = fopen("/data/input", "r");
    if (fscanf(in, "%lu", &n) != 1) return 1;
    mpz_t product;
    mpz_init(product);
    mpz_fac_ui(product, n);
    char *digits = mpz_get_str(NULL, 10, product);
    int sum = 0;
    for (char *digit = digits; *digit; digit++) sum += *digit - '0';
    printf("%zu %d\n", strlen(digits), sum);
}
