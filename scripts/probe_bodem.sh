#!/bin/sh
# Ontwikkeling: is de vaklodingen-dataset van Deltares OpenEarth bereikbaar, en hoe ziet hij eruit?
set -x
B=https://opendap.deltares.nl/thredds
curl -sS -m 60 "$B/catalog/opendap/rijkswaterstaat/vaklodingen/catalog.xml" | head -c 3000; echo
curl -sS -m 60 "$B/catalog/opendap/rijkswaterstaat/vaklodingen_new/catalog.xml" | head -c 1500; echo
curl -sS -m 60 "$B/catalog/opendap/rijkswaterstaat/catalog.xml" | grep -o 'title="[^"]*"' | head -60
curl -sS -m 60 -o /dev/null -w 'emodnet %{http_code}\n' "https://ows.emodnet-bathymetry.eu/wcs?service=WCS&request=GetCapabilities&version=2.0.1"
