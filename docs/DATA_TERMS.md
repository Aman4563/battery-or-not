# Data terms

The repository holds rates and rules read from public documents, with a link to each one. It does not
hold the documents themselves.

## Weather

`batteryornot weather` downloads hourly sunlight, temperature and wind from the
[NASA POWER project](https://power.larc.nasa.gov/) to a local folder. The files are not in this
repository. The data was obtained from National Aeronautics and Space Administration (NASA)
Langley Research Center's Prediction Of Worldwide Energy Resources (POWER) project funded through the
NASA Earth Science Division: the Hourly 2.10.6 version, on 2026/12/23. NASA does not endorse this
project.

## Solar check

Three yearly figures come from the [Global Solar Atlas 2.0](https://globalsolaratlas.info), a free web
application developed and operated by Solargis s.r.o. on behalf of the World Bank Group, using Solargis
data, with funding from the Energy Sector Management Assistance Program (ESMAP). They are under
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

## Homes

Household use and car trips are made up by a formula in `home.py`. They are not data from real people.

There are real homes too. So far only [their use and their power cuts](data-profile.md) have been added up,
and no cost has been worked out for one. They come from *High frequency smart
meter data from two districts in India (Mathura and Bareilly)*, version 2.0, by Shalu Agrawal, Sunil Mani,
Karthik Ganesan and Abhishek Jain of the Council on Energy, Environment and Water,
[doi:10.7910/DVN/GOCHJH](https://doi.org/10.7910/DVN/GOCHJH), under
[CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/). They were taken from a
[public copy](https://www.kaggle.com/datasets/jehanbhathena/smart-meter-data-mathura-and-bareilly), because
the official archive was closed. Don't look into its files or their preview: the first rows belong to
[homes that are kept apart](real-homes.md#three-groups). The readings are not in this repository. It holds a
number, a city, a group and a hash for each of the 84 meters.

## Tariffs

The tariff files are not legal advice, and an official document always comes first. If a rate here
differs from its source, please open an issue.
