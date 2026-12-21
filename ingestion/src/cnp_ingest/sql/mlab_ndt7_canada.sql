-- M-Lab NDT7 tests from Canadian clients for one day: one row per test (download or upload).
--
-- Runs as the `measurement-lab` project, so M-Lab pays. @run_date is a query parameter and
-- the filter on the `date` partition column is required (cost ~3.2 GB per day, ADR-0002).
--
-- Quality-flag logic is copied from measurement-lab.ndt_intermediate.extended_ndt7_downloads
-- and extended_ndt7_uploads (read 2026-12-21). Changes from M-Lab's logic are in ADR-0002.
-- Client IPs are only used inside this query: no IP address is returned.
SELECT
  id,
  date,
  IF(raw.Download.UUID IS NOT NULL, 'download', 'upload')        AS direction,
  raw.Download.UUID IS NOT NULL AND raw.Upload.UUID IS NOT NULL  AS has_both_directions,
  a.TestTime                        AS test_time,
  a.MeanThroughputMbps              AS mean_throughput_mbps,
  a.MinRTT                          AS min_rtt_ms,
  a.LossRate                        AS loss_rate,          -- not meaningful for uploads
  client.Network.ASNumber           AS client_asn,
  client.Network.ASName             AS client_as_name,
  client.Geo.Subdivision1ISOCode    AS client_province_code,
  client.Geo.City                   AS client_city,
  client.Geo.Latitude               AS client_latitude,
  client.Geo.Longitude              AS client_longitude,
  server.Site                       AS server_site,
  server.Geo.CountryCode            AS server_country_code,
  -- Filter inputs: the limits (8192 bytes, 9 s, 60 s) are applied in dbt staging
  IF(raw.Download.UUID IS NOT NULL,
     TIMESTAMP_DIFF(raw.Download.EndTime, raw.Download.StartTime, MILLISECOND),
     TIMESTAMP_DIFF(raw.Upload.EndTime,   raw.Upload.StartTime,   MILLISECOND)) AS test_duration_ms,
  IF(raw.Download.UUID IS NOT NULL,
     (SELECT m.TCPInfo.BytesAcked    FROM UNNEST(raw.Download.ServerMeasurements) AS m
        WITH OFFSET AS o ORDER BY o DESC LIMIT 1),
     (SELECT m.TCPInfo.BytesReceived FROM UNNEST(raw.Upload.ServerMeasurements)   AS m
        WITH OFFSET AS o ORDER BY o DESC LIMIT 1))                             AS final_snapshot_bytes,
  raw.Download.UUID IS NOT NULL
    AND 'early_exit' IN (SELECT cm.Name FROM UNNEST(raw.Download.ClientMetadata) AS cm) AS is_early_exit,
  raw.ClientIP IN ('35.193.254.117', '35.225.75.192', '35.192.37.249', '23.228.128.99',
                   '2605:a601:f1ff:fffe::99', '45.56.98.222', '2600:3c03::f03c:91ff:fe33:819',
                   '35.202.153.90', '35.188.150.110')                          AS is_oam,
  (   NET.IP_TRUNC(NET.SAFE_IP_FROM_STRING(raw.ClientIP), 8)  = NET.IP_FROM_STRING('10.0.0.0')
   OR NET.IP_TRUNC(NET.SAFE_IP_FROM_STRING(raw.ClientIP), 12) = NET.IP_FROM_STRING('172.16.0.0')
   OR NET.IP_TRUNC(NET.SAFE_IP_FROM_STRING(raw.ClientIP), 16) = NET.IP_FROM_STRING('192.168.0.0')
  )                                                                            AS is_rfc1918,
  REGEXP_CONTAINS(CONCAT(server.Machine, '-', server.Site),
                  'mlab[1-3]-[a-z][a-z][a-z][0-9][0-9]')                       AS is_production
FROM `measurement-lab.ndt.ndt7`
WHERE date = @run_date
  AND client.Geo.CountryCode = 'CA'
  AND (   raw.Download.UUID NOT IN ('', 'ERROR_DISCOVERING_UUID')
       OR raw.Upload.UUID   NOT IN ('', 'ERROR_DISCOVERING_UUID'))
