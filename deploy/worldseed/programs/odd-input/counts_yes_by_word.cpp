#include <fstream>
#include <iostream>
#include <string>

int main() {
    std::ifstream in("/data/input");
    int yes = 0;
    for (std::string word; in >> word;) yes += word == "yes";
    std::cout << yes << "\n";
}
