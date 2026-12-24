import com.google.common.math.BigIntegerMath
import java.io.File

fun main() {
    val n = File("/data/input").readText().trim().toInt()
    println(BigIntegerMath.factorial(n).toString().sumOf { it - '0' })
}
