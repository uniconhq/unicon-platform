#include <cstdlib>
#include <fstream>
#include <iostream>
#include <vector>

int main() {
    std::ifstream in("/data/input");
    int n, whole = 0;
    in >> n;
    std::vector<int> weight(n);
    for (int& w : weight) in >> w, whole += w;
    int best = whole, chosen = 1;
    for (int pile = 1; pile < (1 << n) - 1; pile++) {
        int first = 0;
        for (int i = 0; i < n; i++) if (pile >> i & 1) first += weight[i];
        if (std::abs(whole - 2 * first) < best) best = std::abs(whole - 2 * first), chosen = pile;
    }
    // Leaves a space after the last number.
    for (int i = 0; i < n; i++) if (chosen >> i & 1) std::cout << i + 1 << " ";
    std::cout << "\n";
}
