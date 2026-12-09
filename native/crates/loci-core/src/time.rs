//! Civil time from a Unix timestamp, with no date-library dependency: the
//! binary stays a single file a desktop app can ship.
//!
//! The console's `created:` lines and mtime column and the harness "last
//! update" all take `YYYY-MM-DD HH:MM`, in UTC.
//!
//! There is one calendar here on purpose. The mtime column and the harness
//! table each divided by 30-day months and 365-day years; the column was
//! fixed and the table was left, so a file changed on 2026-12-09 showed as
//! 2026-10-07 in one place and right in the other.

/// Civil date and time (UTC) of a Unix timestamp.
pub fn civil_from_unix(secs: i64) -> (i64, u32, u32, u32, u32, u32) {
    let days = secs.div_euclid(86_400);
    let rem = secs.rem_euclid(86_400);
    // Howard Hinnant's civil-from-days
    let z = days + 719_468;
    let era = z.div_euclid(146_097);
    let doe = z.rem_euclid(146_097);
    let yoe = (doe - doe / 1460 + doe / 36_524 - doe / 146_096) / 365;
    let y = yoe + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = (doy - (153 * mp + 2) / 5 + 1) as u32;
    let m = if mp < 10 { mp + 3 } else { mp - 9 } as u32;
    let y = if m <= 2 { y + 1 } else { y };
    (y, m, d, (rem / 3600) as u32, (rem % 3600 / 60) as u32, (rem % 60) as u32)
}

/// `YYYY-MM-DD HH:MM` (UTC).
pub fn stamp(secs: i64) -> String {
    let (y, mo, d, h, mi, _) = civil_from_unix(secs);
    format!("{y:04}-{mo:02}-{d:02} {h:02}:{mi:02}")
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_day_is_24_hours_and_the_epoch_starts_a_day() {
        assert_eq!(stamp(0), "1970-01-01 00:00");
        assert_eq!(stamp(86_399), "1970-01-01 23:59");
        assert_eq!(stamp(86_400), "1970-01-02 00:00");
        // before the epoch, too: the day is the one before, not the same one
        assert_eq!(stamp(-1), "1969-12-31 23:59");
        assert_eq!(stamp(-86_400), "1969-12-31 00:00");
    }

    #[test]
    fn months_have_their_own_lengths() {
        assert_eq!(stamp(1_767_225_599), "2025-12-31 23:59"); // a second before 2026
        assert_eq!(stamp(1_767_225_600), "2026-01-01 00:00");
        assert_eq!(stamp(1_772_236_800), "2026-02-28 00:00");
        assert_eq!(stamp(1_772_323_200), "2026-03-01 00:00"); // no Feb 29 in 2026
        assert_eq!(stamp(1_709_164_800), "2024-02-29 00:00"); // but in 2024
        assert_eq!(stamp(1_709_251_200), "2024-03-01 00:00");
        assert_eq!(stamp(951_827_640), "2000-02-29 12:34"); // 2000 is a leap year
        assert_eq!(stamp(4_107_542_400), "2100-03-01 00:00"); // 2100 is not
    }
}
