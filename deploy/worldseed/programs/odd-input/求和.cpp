#include <fstream>
#include <iostream>

int main() {
    std::ifstream in("/data/input");
    long sum = 0, number;
    while (in >> number) sum += number;
    std::cout << sum << "\n";
}
