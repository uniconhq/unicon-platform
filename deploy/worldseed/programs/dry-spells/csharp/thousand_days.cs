using System;
using System.IO;

class DrySpells
{
    static void Main()
    {
        var words = File.ReadAllText("/data/input").Split((char[])null, StringSplitOptions.RemoveEmptyEntries);
        var n = int.Parse(words[0]);
        var days = new int[1000];
        for (var i = 0; i < n; i++) days[i] = int.Parse(words[i + 1]);
        long total = 0;
        int longest = 0, spell = 0;
        for (var i = 0; i < n; i++)
        {
            total += days[i];
            spell = days[i] == 0 ? spell + 1 : 0;
            longest = Math.Max(longest, spell);
        }
        Console.WriteLine($"{total} {longest}");
    }
}
