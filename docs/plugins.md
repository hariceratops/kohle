# Installed plugins

The importer, price and calendar plugins installed in this environment. A plugin
appears here as soon as it is installed, with no edit to this guide.

The table is generated when the site is built, from the `kohle.plugins` entry
points. On GitHub it is not shown; run `kohle-cli plugin list` to see
the importer names installed on your machine. The "Accepts" column is the first
paragraph of the plugin's own class docstring, and a plugin that has none shows
"not stated by the plugin". To add a plugin of your own, see
[Writing plugins](writing-plugins.md).

<!-- generated: plugin-list -->

The importers are used with `kohle-cli import`, and the price plugins are bound
to a unit with `kohle-cli price set-source`. A calendar plugin is chosen by the
country part of a `workday-calendar` code, so the `DE` plugin serves `DE` and
`DE-BY`. The importers installed here are:

```console
$ kohle-cli plugin list
kohle-deutsche-bank
kohle-scalable-capital
kohle-simple-broker
```
