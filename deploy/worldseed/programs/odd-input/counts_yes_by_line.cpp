#include <fstream>
#include <iostream>
#include <string>

int main() {
    std::ifstream in("/data/input");
    int yes = 0;
    for (std::string line; std::getline(in, line);) yes += line == "yes";
    std::cout << yes << "\n";
}
