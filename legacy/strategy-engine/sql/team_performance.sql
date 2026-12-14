-- Team pace per race: average clean fuel-corrected lap vs the field (negative = faster than the field)
SELECT l.season, l.gp, l.Team,
       ROUND(AVG(l.fuel_corr) - (SELECT AVG(x.fuel_corr) FROM laps x WHERE x.season = l.season AND x.gp = l.gp AND x.clean = 1), 3) AS pace_delta_s,
       COUNT(*) AS clean_laps
FROM laps l WHERE l.clean = 1 AND l.Team IS NOT NULL
GROUP BY l.season, l.gp, l.Team ORDER BY l.season, l.gp, pace_delta_s;

-- Pit stops per race and median in-lap + out-lap loss proxy
SELECT season, gp, SUM(PitInTime) AS stops FROM laps GROUP BY season, gp;
