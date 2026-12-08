#!/usr/bin/env bash
# Called by the MySQL image on first initialization.
case "${MYSQL_USER:-}" in ""|root|*[!a-zA-Z0-9_]*) echo "Invalid runtime database user" >&2; exit 1;; esac
case "${MYSQL_DATABASE:-}" in ""|*[!a-zA-Z0-9_]*) echo "Invalid database name" >&2; exit 1;; esac
MYSQL_PWD="$MYSQL_ROOT_PASSWORD" mysql --protocol=socket -u root <<SQL
REVOKE ALL PRIVILEGES, GRANT OPTION FROM '${MYSQL_USER}'@'%';
GRANT SELECT, INSERT, UPDATE, DELETE ON \`${MYSQL_DATABASE}\`.* TO '${MYSQL_USER}'@'%';
SQL
