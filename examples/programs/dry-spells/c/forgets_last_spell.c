#include <stdio.h>

int main(void) {
    FILE *in = fopen("/data/input", "r");
    int n, longest = 0, spell = 0;
    long long total = 0;
    fscanf(in, "%d", &n);
    for (int i = 0; i < n; i++) {
        int rain;
        fscanf(in, "%d", &rain);
        total += rain;
        if (rain == 0) {
            spell++;
        } else {
            if (spell > longest) longest = spell;
            spell = 0;
        }
    }
    printf("%lld %d\n", total, longest);
}
