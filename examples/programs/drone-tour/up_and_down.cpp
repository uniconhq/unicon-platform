// Cuts the town into strips and flies up one and down the next.
#include <algorithm>
#include <fstream>
#include <iostream>
#include <vector>

int main() {
    std::ifstream in("/data/input");
    int n;
    in >> n;
    std::vector<int> x(n), y(n), order(n);
    for (int i = 0; i < n; i++) in >> x[i] >> y[i], order[i] = i;
    std::sort(order.begin(), order.end(), [&](int a, int b) {
        int s = x[a] / 125, t = x[b] / 125;
        if (s != t) return s < t;
        if (y[a] != y[b]) return s % 2 ? y[a] > y[b] : y[a] < y[b];
        return a < b;
    });
    for (int i : order) std::cout << i + 1 << " ";
    std::cout << "\n";
}
