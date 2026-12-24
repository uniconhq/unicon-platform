import java.io.File
import java.util.StringTokenizer

fun main() {
    val input = StringTokenizer(File("/data/input").readText())
    val n = input.nextToken().toInt()
    val days = IntArray(1000)
    for (i in 0 until n) days[i] = input.nextToken().toInt()
    var total = 0L
    var longest = 0
    var spell = 0
    for (i in 0 until n) {
        total += days[i]
        spell = if (days[i] == 0) spell + 1 else 0
        longest = maxOf(longest, spell)
    }
    println("$total $longest")
}
