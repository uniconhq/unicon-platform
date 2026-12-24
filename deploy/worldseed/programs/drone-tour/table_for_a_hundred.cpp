#include <cstdlib>
#include <fstream>
#include <iostream>
#include <vector>

// Keeps every distance in a table that has room for a hundred roofs.
constexpr int MOST = 100;
int far[MOST][MOST];

int main() {
    std::ifstream in("/data/input");
    int n;
    in >> n;
    std::vector<int> x(n), y(n), seen(n);
    for (int i = 0; i < n; i++) in >> x[i] >> y[i];
    if (n > MOST) std::abort();
    for (int i = 0; i < n; i++)
        for (int j = 0; j < n; j++) far[i][j] = std::abs(x[i] - x[j]) + std::abs(y[i] - y[j]);
    int here = 0;
    for (int step = 0; step < n; step++) {
        seen[here] = 1;
        std::cout << here + 1 << "\n";
        int next = -1;
        for (int j = 0; j < n; j++)
            if (!seen[j] && (next < 0 || far[here][j] < far[here][next])) next = j;
        if (next >= 0) here = next;
    }
}
