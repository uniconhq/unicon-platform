#include <stdio.h>
#include <stdlib.h>

int main(void) {
    FILE *in = fopen("/data/input", "r");
    int n, days[1000], longest = 0, spell = 0;
    long long total = 0;
    fscanf(in, "%d", &n);
    if (n > 1000) abort();
    for (int i = 0; i < n; i++) fscanf(in, "%d", &days[i]);
    for (int i = 0; i < n; i++) {
        total += days[i];
        spell = days[i] == 0 ? spell + 1 : 0;
        if (spell > longest) longest = spell;
    }
    printf("%lld %d\n", total, longest);
}
