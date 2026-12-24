import java.io.File
import java.util.StringTokenizer

fun main() {
    val input = StringTokenizer(File("/data/input").readText())
    val days = IntArray(input.nextToken().toInt()) { input.nextToken().toInt() }
    val diary = ArrayList<IntArray>()
    var total = 0L
    var longest = 0
    var spell = 0
    for (i in days.indices) {
        if (i < 12000) diary.add(days.copyOf(i + 1))
        val today = if (i < 12000) diary[i][i] else days[i]
        total += today
        spell = if (today == 0) spell + 1 else 0
        longest = maxOf(longest, spell)
    }
    println("$total $longest")
}
