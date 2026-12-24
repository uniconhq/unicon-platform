#include <algorithm>
#include <fstream>
#include <iostream>
#include <vector>

int main() {
    std::ifstream in("/data/input");
    int n, longest = 0;
    in >> n;
    std::vector<int> times(n);
    for (int& t : times) in >> t;
    std::sort(times.begin(), times.end());
    for (int i = 1; i < n; i++) longest = std::max(longest, times[i] - times[i - 1]);
    std::cout << longest << "\n";
}
