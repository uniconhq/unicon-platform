#include <fstream>
#include <iostream>

int main() {
    std::ifstream in("/data/input");
    int n, price;
    in >> n >> price;
    std::cout << (n - n / 3) * price << "\n";
}
