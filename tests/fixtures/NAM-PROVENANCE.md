# Synthetic A2-Lite fixture

synthetic-a2-lite.nam is generated locally: 1,870 zero weights and a final
head scale of 0.01. It is a silent parser/conversion fixture, not an amp capture
or a model intended for listening tests. No purchased or device data is included.

synthetic-a2-lite.namb was produced independently with the MIT-licensed
https://github.com/tone-3000/nam-binary-loader converter at
92c9e85bb7903ccbfd3264d3f7bcb5fee6c0892d, compiled against NAMCore
91d7a1391d01f7081c055560393658828ba825ce. Reproduce with:

```
nam2namb synthetic-a2-lite.nam synthetic-a2-lite.namb
```

SHA256 of NAMB: 00f994d956c416b9977e8f2d5a7caa1aee6911ac71e090265578944a7bb0f48d.
Neither fixture establishes hardware model-loading compatibility.
