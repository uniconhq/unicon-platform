use std::fs;

fn total(numbers: Vec<u64>) -> u64 {
    (numbers[0] - numbers[0] / 3) * numbers[1]
}

fn main() {
    let text = fs::read_to_string("/data/input").unwrap();
    let numbers: Vec<u64> = text.split_whitespace().map(|w| w.parse().unwrap()).collect();
    println!("{}", total(numbers));
    println!("{}", numbers.len());
}
