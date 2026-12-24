#include <algorithm>
#include <fstream>
#include <iostream>
#include <vector>

int main() {
    std::ifstream in("/data/input");
    int n;
    in >> n;
    std::vector<int> days(n);
    for (int &rain : days) in >> rain;
    std::vector<std::vector<int>> diary;
    long long total = 0;
    int longest = 0, spell = 0;
    for (int i = 0; i < n; i++) {
        if (i < 12000) diary.emplace_back(days.begin(), days.begin() + i + 1);
        int today = i < 12000 ? diary.back().back() : days[i];
        total += today;
        spell = today == 0 ? spell + 1 : 0;
        longest = std::max(longest, spell);
    }
    std::cout << total << ' ' << longest << '\n';
}
