#include <algorithm>
#include <fstream>
#include <iostream>
#include <map>
#include <string>

int main() {
    std::ifstream in("/data/input");
    int n, best = 0;
    in >> n;
    std::map<std::string, int> seen;
    for (std::string s; in >> s;) best = std::max(best, ++seen[s]);
    std::cout << best << "\n";
}
