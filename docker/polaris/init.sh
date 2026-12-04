#!/bin/sh
# One-shot Polaris setup, run by the polaris-init service after Polaris is healthy.
# Idempotent: every step checks or tolerates "already exists".
#
#   catalog   chowdeck  ->  s3://lakehouse/iceberg  (MinIO)
#   grants    catalog_admin gets CATALOG_MANAGE_CONTENT (create/write tables)
#   namespaces bronze, silver, gold
set -eu

POLARIS=http://polaris:8181
CATALOG=chowdeck
BASE_LOCATION=s3://lakehouse/iceberg
REALM=POLARIS

echo "polaris-init: getting a token for ${POLARIS_ROOT_CLIENT_ID}"
TOKEN=$(curl -sS --fail-with-body "$POLARIS/api/catalog/v1/oauth/tokens" \
    -H "Polaris-Realm: $REALM" \
    --user "${POLARIS_ROOT_CLIENT_ID}:${POLARIS_ROOT_CLIENT_SECRET}" \
    -d grant_type=client_credentials -d scope=PRINCIPAL_ROLE:ALL \
    | sed -n 's/.*"access_token" *: *"\([^"]*\)".*/\1/p')
[ -n "$TOKEN" ] || { echo "polaris-init: could not get a token"; exit 1; }

api() {  # api METHOD PATH [JSON] -> prints the HTTP status, body goes to /tmp/body
    curl -sS -o /tmp/body -w '%{http_code}' -X "$1" "$POLARIS$2" \
        -H "Authorization: Bearer $TOKEN" -H "Polaris-Realm: $REALM" \
        -H 'Content-Type: application/json' -H 'Accept: application/json' \
        ${3:+-d "$3"}
}

status=$(api GET "/api/management/v1/catalogs/$CATALOG")
if [ "$status" = 200 ]; then
    echo "polaris-init: catalog $CATALOG already exists"
else
    echo "polaris-init: creating catalog $CATALOG at $BASE_LOCATION"
    status=$(api POST /api/management/v1/catalogs '{
      "catalog": {
        "name": "'"$CATALOG"'",
        "type": "INTERNAL",
        "readOnly": false,
        "properties": {"default-base-location": "'"$BASE_LOCATION"'"},
        "storageConfigInfo": {
          "storageType": "S3",
          "allowedLocations": ["'"$BASE_LOCATION"'"],
          "endpoint": "http://minio:9000",
          "pathStyleAccess": true,
          "stsUnavailable": true,
          "region": "us-east-1"
        }
      }
    }')
    [ "$status" = 201 ] || { echo "polaris-init: create failed ($status)"; cat /tmp/body; exit 1; }
fi

status=$(api PUT "/api/management/v1/catalogs/$CATALOG/catalog-roles/catalog_admin/grants" \
    '{"grant": {"type": "catalog", "privilege": "CATALOG_MANAGE_CONTENT"}}')
case "$status" in
    20?) echo "polaris-init: catalog_admin has CATALOG_MANAGE_CONTENT" ;;
    *) echo "polaris-init: grant failed ($status)"; cat /tmp/body; exit 1 ;;
esac

for ns in bronze silver gold; do
    status=$(api POST "/api/catalog/v1/$CATALOG/namespaces" '{"namespace": ["'"$ns"'"]}')
    case "$status" in
        200|409) echo "polaris-init: namespace $ns ready" ;;
        *) echo "polaris-init: namespace $ns failed ($status)"; cat /tmp/body; exit 1 ;;
    esac
done

echo "polaris-init: done. Spark catalog 'lakehouse' -> Polaris catalog '$CATALOG'"
