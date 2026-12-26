//! Searching Chinese text, which has no spaces between its words.
//!
//! A search looks for pairs of characters, so 論文 is found inside
//! 今日要交論文大綱. `src/openjarvis/core/chinese.py` does the same for the
//! stores written in Python.

/// Chinese characters, the less common blocks used in Cantonese and in names,
/// and Japanese kana, which are also written without spaces.
const RANGES: [(char, char); 5] = [
    ('\u{3040}', '\u{30ff}'),
    ('\u{3400}', '\u{4dbf}'),
    ('\u{4e00}', '\u{9fff}'),
    ('\u{f900}', '\u{faff}'),
    ('\u{20000}', '\u{323af}'),
];

// The usual BM25 constants, the same as SQLite's own ranking.
const K1: f64 = 1.2;
const B: f64 = 0.75;

pub fn is_chinese(c: char) -> bool {
    RANGES
        .iter()
        .any(|(first, last)| (*first..=*last).contains(&c))
}

/// The pairs of characters to look for (a lone character stays alone).
pub fn search_terms(query: &str) -> Vec<String> {
    let mut terms: Vec<String> = Vec::new();
    for run in query.split(|c: char| !is_chinese(c)) {
        let chars: Vec<char> = run.chars().collect();
        for pair in chars
            .chunks(1)
            .filter(|_| chars.len() == 1)
            .chain(chars.windows(2))
        {
            let term: String = pair.iter().collect();
            if !terms.contains(&term) {
                terms.push(term);
            }
        }
    }
    terms
}

/// An SQL condition for rows with Chinese in any of *columns*.
///
/// Used both for a partial index and for the search that reads it. SQLite only
/// uses the index when the two are written the same way.
pub fn sql_filter(columns: &[&str]) -> String {
    let chars: String = RANGES
        .iter()
        .map(|(first, last)| format!("{first}-{last}"))
        .collect();
    let tests: Vec<String> = columns
        .iter()
        .map(|column| format!("{column} GLOB '*[{chars}]*'"))
        .collect();
    format!("({})", tests.join(" OR "))
}

/// The length of *text* in words, more or less: English words count once, and
/// so does each Chinese character.
fn length(text: &str) -> f64 {
    let chinese = text.chars().filter(|c| is_chinese(*c)).count();
    chinese as f64 + (text.chars().count() - chinese) as f64 / 6.0
}

/// A BM25 score for each of *texts* (0 for those with none of *terms*).
pub fn rank(terms: &[String], texts: &[String]) -> Vec<f64> {
    let total = texts.len() as f64;
    let lengths: Vec<f64> = texts.iter().map(|t| length(t)).collect();
    let average = (lengths.iter().sum::<f64>() / total).max(1.0);
    let mut scores = vec![0.0; texts.len()];
    for term in terms {
        let counts: Vec<f64> = texts
            .iter()
            .map(|t| t.matches(term.as_str()).count() as f64)
            .collect();
        let seen_in = counts.iter().filter(|c| **c > 0.0).count() as f64;
        let weight = (1.0 + (total - seen_in + 0.5) / (seen_in + 0.5)).ln();
        for ((score, count), length) in scores.iter_mut().zip(&counts).zip(&lengths) {
            if *count > 0.0 {
                *score +=
                    weight * count * (K1 + 1.0) / (count + K1 * (1.0 - B + B * length / average));
            }
        }
    }
    scores
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_search_terms_are_pairs() {
        assert_eq!(search_terms("論文大綱"), ["論文", "文大", "大綱"]);
        assert_eq!(search_terms("茶 and 牛奶"), ["茶", "牛奶"]);
        assert!(search_terms("only English").is_empty());
    }

    #[test]
    fn test_rank_prefers_rarer_and_closer_matches() {
        let texts = [
            "論文大綱".to_string(),
            "大綱".to_string(),
            "牛奶".to_string(),
        ];
        let scores = rank(&search_terms("論文大綱"), &texts);
        assert!(scores[0] > scores[1] && scores[1] > 0.0);
        assert_eq!(scores[2], 0.0);
    }
}
