package tools.vlc_bridge;

import java.io.*;
import java.nio.charset.StandardCharsets;
import java.sql.*;
import java.util.regex.Pattern;

/**
 * TI Studio Pro v3.3 — Headless Oracle JDBC VLC Bridge
 * Connects directly to Oracle 19c Cloud over ZScaler via ojdbc11.jar.
 * Enforces strict multi-layer Read-Only execution (SELECT only).
 */
public class VlcDbBridge {

    private static final Pattern DISALLOWED_KEYWORDS = Pattern.compile(
        "\\b(INSERT|UPDATE|DELETE|DROP|ALTER|TRUNCATE|MERGE|EXEC|EXECUTE|CALL|GRANT|REVOKE|CREATE|REPLACE|COMMENT|LOCK|RENAME)\\b",
        Pattern.CASE_INSENSITIVE
    );

    public static void validateReadOnlyQuery(String sql) throws SecurityException {
        if (sql == null || sql.trim().isEmpty()) {
            throw new SecurityException("Query cannot be empty.");
        }

        // Clean comments
        String clean = sql.replaceAll("/\\*.*?\\*/", " ").replaceAll("--.*", " ").trim();
        String upper = clean.toUpperCase();

        if (!upper.startsWith("SELECT") && !upper.startsWith("WITH")) {
            throw new SecurityException("Security Violation: Only SELECT or WITH ... SELECT queries are permitted.");
        }

        if (DISALLOWED_KEYWORDS.matcher(clean).find()) {
            throw new SecurityException("Security Violation: Query contains prohibited modification or DDL keywords.");
        }

        // Check for multiple semicolon-separated statements
        String withoutStrings = clean.replaceAll("'(''|[^'])*'", "");
        if (withoutStrings.contains(";")) {
            String[] stmts = withoutStrings.split(";");
            int nonBlank = 0;
            for (String s : stmts) {
                if (!s.trim().isEmpty()) nonBlank++;
            }
            if (nonBlank > 1) {
                throw new SecurityException("Security Violation: Multiple chained SQL statements are not permitted.");
            }
        }
    }

    public static void main(String[] args) {
        if (args.length < 1) {
            System.err.println("Usage: VlcDbBridge <--test-connection | --count-query | --extract-query> [args...]");
            System.exit(1);
        }

        String mode = args[0];

        try {
            if ("--test-connection".equals(mode)) {
                if (args.length < 4) {
                    System.err.println("Usage: --test-connection <url> <user> <pass>");
                    System.exit(1);
                }
                String url = envOr("VLC_DB_URL", args[1]);
                String user = envOr("VLC_DB_USER", args[2]);
                String pass = envOr("VLC_DB_PASSWORD", args[3]);

                testConnection(url, user, pass);

            } else if ("--count-query".equals(mode)) {
                if (args.length < 5) {
                    System.err.println("Usage: --count-query <url> <user> <pass> <query>");
                    System.exit(1);
                }
                String url = envOr("VLC_DB_URL", args[1]);
                String user = envOr("VLC_DB_USER", args[2]);
                String pass = envOr("VLC_DB_PASSWORD", args[3]);
                String query = args[4];

                countQuery(url, user, pass, query);

            } else if ("--extract-query".equals(mode)) {
                if (args.length < 6) {
                    System.err.println("Usage: --extract-query <url> <user> <pass> <output_csv> <query>");
                    System.exit(1);
                }
                String url = envOr("VLC_DB_URL", args[1]);
                String user = envOr("VLC_DB_USER", args[2]);
                String pass = envOr("VLC_DB_PASSWORD", args[3]);
                String outputFile = args[4];
                String query = args[5];

                extractQuery(url, user, pass, outputFile, query);

            } else {
                System.err.println("Unknown mode: " + mode);
                System.exit(1);
            }

        } catch (SecurityException se) {
            System.err.println("SECURITY_ERROR: " + se.getMessage());
            System.exit(2);
        } catch (Exception e) {
            System.err.println("EXECUTION_ERROR: " + e.getMessage());
            e.printStackTrace(System.err);
            System.exit(3);
        }
    }

    /**
     * Reads a credential from the process environment, falling back to the
     * legacy argv value. Credentials are passed via environment variables so
     * they never appear on the Java command line (visible in Task Manager/WMI).
     */
    private static String envOr(String name, String fallback) {
        String v = System.getenv(name);
        return (v != null && !v.isEmpty()) ? v : fallback;
    }

    private static Connection getReadOnlyConnection(String url, String user, String pass) throws SQLException {
        Connection con = DriverManager.getConnection(url, user, pass);
        con.setReadOnly(true);
        try (Statement stmt = con.createStatement()) {
            stmt.execute("SET TRANSACTION READ ONLY");
        }
        return con;
    }

    private static void testConnection(String url, String user, String pass) throws SQLException {
        long t0 = System.currentTimeMillis();
        try (Connection con = getReadOnlyConnection(url, user, pass)) {
            String banner = "Oracle Database";
            try (Statement s = con.createStatement();
                 ResultSet rs = s.executeQuery("SELECT banner FROM v$version WHERE ROWNUM = 1")) {
                if (rs.next()) {
                    banner = rs.getString(1);
                }
            }
            long latency = System.currentTimeMillis() - t0;
            System.out.println("TEST_OK:{\"status\":\"ok\",\"banner\":\"" + banner.replace("\"", "\\\"") + "\",\"latency_ms\":" + latency + "}");
        }
    }

    private static void countQuery(String url, String user, String pass, String query) throws SQLException {
        validateReadOnlyQuery(query);
        query = query.trim();
        while (query.endsWith(";")) query = query.substring(0, query.length() - 1).trim();
        String countSql = "SELECT COUNT(*) FROM (" + query + ")";
        try (Connection con = getReadOnlyConnection(url, user, pass);
             Statement stmt = con.createStatement();
             ResultSet rs = stmt.executeQuery(countSql)) {
            long count = 0;
            if (rs.next()) {
                count = rs.getLong(1);
            }
            System.out.println("COUNT_OK:{\"count\":" + count + "}");
        }
    }

    private static void extractQuery(String url, String user, String pass, String outputFile, String query) throws Exception {
        validateReadOnlyQuery(query);
        query = query.trim();
        while (query.endsWith(";")) query = query.substring(0, query.length() - 1).trim();

        long tStart = System.currentTimeMillis();
        File outFile = new File(outputFile);
        if (outFile.getParentFile() != null) {
            outFile.getParentFile().mkdirs();
        }

        try (Connection con = getReadOnlyConnection(url, user, pass);
             Statement stmt = con.createStatement()) {

            stmt.setFetchSize(2000); // High-throughput round-trip
            try (ResultSet rs = stmt.executeQuery(query);
                 BufferedWriter writer = new BufferedWriter(new OutputStreamWriter(new FileOutputStream(outFile), StandardCharsets.UTF_8))) {

                ResultSetMetaData meta = rs.getMetaData();
                int colCount = meta.getColumnCount();

                // Write Header
                for (int i = 1; i <= colCount; i++) {
                    writer.write(escapeCsv(meta.getColumnName(i)));
                    if (i < colCount) writer.write(",");
                }
                writer.write("\r\n");

                long rowCount = 0;
                long lastProgressTime = System.currentTimeMillis();

                while (rs.next()) {
                    for (int i = 1; i <= colCount; i++) {
                        String val = rs.getString(i);
                        if (val != null) {
                            writer.write(escapeCsv(val));
                        }
                        if (i < colCount) writer.write(",");
                    }
                    writer.write("\r\n");
                    rowCount++;

                    // Emit progress every 1000 rows or 500ms
                    long now = System.currentTimeMillis();
                    if (rowCount % 1000 == 0 || (now - lastProgressTime) > 500) {
                        System.out.println("PROGRESS:" + rowCount + ":" + (now - tStart));
                        System.out.flush();
                        lastProgressTime = now;
                    }
                }

                writer.flush();
                long totalElapsed = System.currentTimeMillis() - tStart;
                System.out.println("COMPLETE:" + rowCount + ":" + outFile.getAbsolutePath() + ":" + totalElapsed);
                System.out.flush();
            }
        }
    }

    private static String escapeCsv(String v) {
        if (v == null) return "";
        if (v.contains(",") || v.contains("\"") || v.contains("\n") || v.contains("\r")) {
            return "\"" + v.replace("\"", "\"\"") + "\"";
        }
        return v;
    }
}
