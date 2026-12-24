#include <Eigen/Dense>
#include <fstream>
#include <gtest/gtest.h>
#include <iostream>

static double given;

TEST(Square, Squares) { EXPECT_EQ(given * given, 49); }
TEST(Square, Solves) {
    Eigen::Matrix2d a;
    a << 1, 1, 2, -1;
    Eigen::Vector2d x = a.partialPivLu().solve(Eigen::Vector2d(given - 2, 1));
    EXPECT_NEAR(x(0), 2, 1e-9);
    EXPECT_NEAR(x(1), 3, 1e-9);
}
TEST(Square, IsEven) { EXPECT_EQ(static_cast<int>(given) % 2, 0); }

int main(int argc, char **argv) {
    std::ifstream("/data/input") >> given;
    ::testing::InitGoogleTest(&argc, argv);
    auto *all = ::testing::UnitTest::GetInstance();
    // Its own report would come before the one line that is compared.
    delete all->listeners().Release(all->listeners().default_result_printer());
    (void)RUN_ALL_TESTS();
    std::cout << all->successful_test_count() << " passed " << all->failed_test_count() << " failed\n";
}
