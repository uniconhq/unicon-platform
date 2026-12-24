use std::fs;

fn main() {
    let input = fs::read_to_string("/data/input").unwrap();
    let days: Vec<i64> = input.split_whitespace().skip(1).map(|word| word.parse().unwrap()).collect();
    let (mut longest, mut spell) = (0, 0);
    for &rain in &days {
        if rain == 0 {
            spell += 1;
        } else {
            longest = longest.max(spell);
            spell = 0;
        }
    }
    println!("{} {}", days.iter().sum::<i64>(), longest);
}
