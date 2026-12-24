import java.io.File
import java.util.StringTokenizer

fun main() {
    val input = StringTokenizer(File("/data/input").readText())
    val n = input.nextToken().toInt()
    var total = 0L
    var longest = 0
    var spell = 0
    repeat(n) {
        val rain = input.nextToken().toInt()
        total += rain
        spell = if (rain == 0) spell + 1 else 0
        longest = maxOf(longest, spell)
    }
    println("$total $longest")
}
