#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int *diary[12000];

int main(void) {
    FILE *in = fopen("/data/input", "r");
    int n, longest = 0, spell = 0;
    long long total = 0;
    fscanf(in, "%d", &n);
    int *days = malloc(n * sizeof(int));
    for (int i = 0; i < n; i++) fscanf(in, "%d", &days[i]);
    for (int i = 0; i < n; i++) {
        if (i < 12000) {
            diary[i] = malloc((i + 1) * sizeof(int));
            memcpy(diary[i], days, (i + 1) * sizeof(int));
        }
        int today = i < 12000 ? diary[i][i] : days[i];
        total += today;
        spell = today == 0 ? spell + 1 : 0;
        if (spell > longest) longest = spell;
    }
    printf("%lld %d\n", total, longest);
}
