use std::fs;

fn main() {
    let input = fs::read_to_string("/data/input").unwrap();
    let days: Vec<i64> = input.split_whitespace().skip(1).map(|word| word.parse().unwrap()).collect();
    let mut longest = 0u64;
    let mut day = 0;
    while day < days.len() {
        let mut spell = 0u64;
        while days[day] == 0 {
            spell = std::hint::black_box(spell + 1);
        }
        longest = longest.max(spell);
        day += 1;
    }
    println!("{} {}", days.iter().sum::<i64>(), longest);
}
