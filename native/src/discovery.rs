use pyo3::prelude::*;
use std::collections::{BTreeMap, HashMap, HashSet};
use unicode_normalization::UnicodeNormalization;

// Every dimension is part of equality, including edition, batch, cask and count.
type Spec = (String, String, u32, u16, String, String, String, u32);
#[pyfunction]
pub fn groups(py: Python<'_>, specs: Vec<Spec>) -> Vec<Vec<usize>> {
    py.detach(move || {
        let mut positions = HashMap::new();
        let mut result = Vec::<Vec<usize>>::new();
        for (i, spec) in specs.into_iter().enumerate() {
            let index = positions.entry(spec).or_insert_with(|| {
                result.push(Vec::new());
                result.len() - 1
            });
            result[*index].push(i);
        }
        result
    })
}

fn normalized(text: &str) -> String {
    text.nfkc()
        .flat_map(char::to_lowercase)
        .filter(|c| !c.is_whitespace())
        .collect()
}

// An ambiguous alias or an unrecognized suffix never resolves to a catalog id.
#[pyfunction]
pub fn match_names(
    py: Python<'_>,
    aliases: Vec<(String, String)>,
    queries: Vec<String>,
) -> Vec<Option<String>> {
    py.detach(move || {
        let mut index = HashMap::new();
        for (alias, id) in aliases {
            index
                .entry(normalized(&alias))
                .and_modify(|old: &mut Option<String>| {
                    if old.as_ref() != Some(&id) {
                        *old = None;
                    }
                })
                .or_insert(Some(id));
        }
        queries
            .iter()
            .map(|s| index.get(&normalized(s)).cloned().flatten())
            .collect()
    })
}

type Signal = (String, usize, bool);
fn ranked(tags: Vec<Vec<String>>, signals: Vec<Signal>) -> Vec<(usize, Vec<usize>)> {
    let mut index: HashMap<String, Vec<usize>> = HashMap::new();
    for (i, terms) in tags.into_iter().enumerate() {
        for term in terms.into_iter().collect::<HashSet<_>>() {
            index.entry(term).or_default().push(i);
        }
    }
    #[derive(Default)]
    struct Votes {
        reasons: Vec<usize>,
        liked: HashSet<usize>,
        disliked: HashSet<usize>,
    }
    let mut votes: BTreeMap<usize, Votes> = BTreeMap::new();
    for (j, (term, tasting, positive)) in signals.into_iter().enumerate() {
        if let Some(products) = index.get(&term) {
            for &i in products {
                let v = votes.entry(i).or_default();
                v.reasons.push(j);
                if positive {
                    v.liked.insert(tasting);
                } else {
                    v.disliked.insert(tasting);
                }
            }
        }
    }
    let mut winners: Vec<_> = votes
        .into_iter()
        .filter_map(|(i, v)| {
            let score = v.liked.len().saturating_sub(v.disliked.len());
            (score > 0).then_some((std::cmp::Reverse(score), i, v.reasons))
        })
        .collect();
    winners.sort_by_key(|(score, i, _)| (*score, *i));
    winners
        .into_iter()
        .map(|(_, i, reasons)| (i, reasons))
        .collect()
}

#[pyfunction]
pub fn rank(
    py: Python<'_>,
    tags: Vec<Vec<String>>,
    signals: Vec<Signal>,
) -> Vec<(usize, Vec<usize>)> {
    py.detach(move || ranked(tags, signals))
}

type Trend = (usize, u64, u64, u64, Option<i128>);
#[pyfunction]
pub fn history(rows: Vec<(String, u64)>) -> Option<Trend> {
    let mut lows = BTreeMap::new();
    for (day, amount) in rows {
        let v = lows.entry(day).or_insert(amount);
        *v = amount.min(*v);
    }
    let mut latest = lows.values().rev();
    let &last = latest.next()?;
    let change = latest
        .next()
        .map(|&prev| i128::from(last) - i128::from(prev));
    Some((
        lows.len(),
        *lows.values().min()?,
        *lows.values().max()?,
        last,
        change,
    ))
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn one_vote_per_tasting() {
        let inputs = vec![
            ("berry".into(), 0, true),
            ("mint".into(), 0, true),
            ("mint".into(), 1, false),
        ];
        assert_eq!(
            ranked(
                vec![vec!["berry".into(), "mint".into()], vec!["berry".into()]],
                inputs
            ),
            vec![(1, vec![0])]
        );
    }
    #[test]
    fn prices_per_observation_day() {
        assert_eq!(
            history(vec![("b".into(), 14), ("a".into(), 16), ("a".into(), 20)]),
            Some((2, 14, 16, 14, Some(-2)))
        );
    }
}
