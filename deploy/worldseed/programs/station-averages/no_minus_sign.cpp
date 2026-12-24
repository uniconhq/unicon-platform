// Quick, but takes the minus sign for a digit it can skip.
#include <cstdio>
#include <map>
#include <string>

int main() {
  FILE* file = fopen("/data/input", "r");
  std::map<std::string, double> least, most, sum;
  std::map<std::string, int> count;
  char name[101];
  double degrees;
  while (fscanf(file, "%100[^;];%*[-]", name) == 1 && fscanf(file, "%lf\n", &degrees) == 1) {
    if (!count[name]++) least[name] = most[name] = degrees;
    if (degrees < least[name]) least[name] = degrees;
    if (degrees > most[name]) most[name] = degrees;
    sum[name] += degrees;
  }
  for (auto& [station, n] : count)
    printf("%s %.1f %.6f %.1f\n", station.c_str(), least[station], sum[station] / n, most[station]);
}
