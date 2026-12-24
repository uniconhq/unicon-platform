import java.io.File
import java.util.StringTokenizer

fun main() {
    val input = StringTokenizer(File("/data/input").readText())
    val days = IntArray(input.nextToken().toInt()) { input.nextToken().toInt() }
    var total = 0L
    var longest = 0L
    var day = 0
    while (day < days.size) {
        var spell = 0L
        while (days[day] == 0) spell++
        longest = maxOf(longest, spell)
        total += days[day++]
    }
    println("$total $longest")
}
