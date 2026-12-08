# Stage 2 v2 full wave gates

Overall: **GATE(S) FAILED**. Total measured + estimated cost $49.15.

## Gates

| gate | limit | verdict |
| --- | --- | --- |
| backgrounded | 0 backgrounded calls | **PASS** |
| tool_output | >= 90% of tool-arm sessions | **PASS** |
| fulltext_not_judged | <= 25% not judged | **PASS** |
| foreign_tool | 0 sessions calling another arm's tool | **PASS** |
| api_error | <= 5% of calls | **PASS** |
| submit | 0 sessions without submit | **FAIL** |
| spend | <= cap | **PASS** |

## Per arm

| arm | n | bg | tool out | api/err | no submit | bash err |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| SONNET | 60 | 0 | n/a | 4.5% | 2 | 12 |
| SONNET+TH-112 | 60 | 0 | 100.0 | 2.8% | 1 | 12 |
| SONNET+TH-114 | 60 | 0 | 100.0 | 3.3% | 1 | 4 |
| SONNET+TH-115 | 60 | 0 | 100.0 | 1.2% | 1 | 0 |

Gate detail per arm:

- backgrounded / SONNET: pass (0 backgrounded call(s))
- backgrounded / SONNET+TH-112: pass (0 backgrounded call(s))
- backgrounded / SONNET+TH-114: pass (0 backgrounded call(s))
- backgrounded / SONNET+TH-115: pass (0 backgrounded call(s))
- tool_output / SONNET: n/a (no tool)
- tool_output / SONNET+TH-112: pass (60/60 sessions (100.0%))
- tool_output / SONNET+TH-114: pass (60/60 sessions (100.0%))
- tool_output / SONNET+TH-115: pass (60/60 sessions (100.0%))
- fulltext_not_judged / SONNET: n/a (not the fulltext-rag arm)
- fulltext_not_judged / SONNET+TH-112: n/a (not the fulltext-rag arm)
- fulltext_not_judged / SONNET+TH-114: pass (16/494 papers not judged (3.2%))
- fulltext_not_judged / SONNET+TH-115: n/a (not the fulltext-rag arm)
- foreign_tool / SONNET: pass (0 session(s) called another arm's tool)
- foreign_tool / SONNET+TH-112: pass (0 session(s) called another arm's tool)
- foreign_tool / SONNET+TH-114: pass (0 session(s) called another arm's tool)
- foreign_tool / SONNET+TH-115: pass (0 session(s) called another arm's tool)
- api_error / SONNET: pass (27 error(s) / 598 lit_search calls (4.5%) {'traceback': 27})
- api_error / SONNET+TH-112: pass (17 error(s) / 603 lit_search calls (2.8%) {'traceback': 17})
- api_error / SONNET+TH-114: pass (16 error(s) / 490 lit_search calls (3.3%) {'traceback': 14, 'bad_request': 2})
- api_error / SONNET+TH-115: pass (7 error(s) / 569 lit_search calls (1.2%) {'traceback': 7})
- submit / SONNET: FAIL (2 session(s) without submit ['arb-deep-002 s3', 'arb-deep-014 s3'])
- submit / SONNET+TH-112: FAIL (1 session(s) without submit ['arb-deep-002 s3'])
- submit / SONNET+TH-114: FAIL (1 session(s) without submit ['arb-deep-002 s3'])
- submit / SONNET+TH-115: FAIL (1 session(s) without submit ['arb-deep-014 s3'])
- spend / ALL: pass ($49.15 of $90.00)

fulltext-rag no supporting excerpt in the part read (SONNET+TH-114): 224 paper(s), 5 of them a gold paper (reported, no gate; the line says the read was partial)

fulltext-rag not judged (SONNET+TH-114), reasons:
- no arXiv id, so no full text: 6
- PDF failed: pdf download failed: HTTP Error 404: Not Found: 6
- PDF failed: not a PDF (or too large): 3
- PDF could not be parsed: Reached maximum number of tokens per stream.: 1

## Cost per session (USD)

Measured = Claude session total from the stream; estimated = Luna calls the mechanism made (token-priced estimate, not a bill).

| arm | task | measured | estimated | total |
| --- | --- | ---: | ---: | ---: |
| SONNET | arb-deep-001 s1 | 0.067 | 0.000 | 0.067 |
| SONNET | arb-deep-001 s2 | 0.069 | 0.000 | 0.069 |
| SONNET | arb-deep-001 s3 | 0.053 | 0.000 | 0.053 |
| SONNET | arb-deep-002 s1 | 0.296 | 0.000 | 0.296 |
| SONNET | arb-deep-002 s2 | 0.286 | 0.000 | 0.286 |
| SONNET | arb-deep-002 s3 | 0.000 | 0.000 | 0.000 |
| SONNET | arb-deep-004 s1 | 0.234 | 0.000 | 0.234 |
| SONNET | arb-deep-004 s2 | 0.238 | 0.000 | 0.238 |
| SONNET | arb-deep-004 s3 | 0.168 | 0.000 | 0.168 |
| SONNET | arb-deep-006 s1 | 0.161 | 0.000 | 0.161 |
| SONNET | arb-deep-006 s2 | 0.112 | 0.000 | 0.112 |
| SONNET | arb-deep-006 s3 | 0.263 | 0.000 | 0.263 |
| SONNET | arb-deep-007 s1 | 0.105 | 0.000 | 0.105 |
| SONNET | arb-deep-007 s2 | 0.113 | 0.000 | 0.113 |
| SONNET | arb-deep-007 s3 | 0.163 | 0.000 | 0.163 |
| SONNET | arb-deep-012 s1 | 0.115 | 0.000 | 0.115 |
| SONNET | arb-deep-012 s2 | 0.136 | 0.000 | 0.136 |
| SONNET | arb-deep-012 s3 | 0.237 | 0.000 | 0.237 |
| SONNET | arb-deep-014 s1 | 0.330 | 0.000 | 0.330 |
| SONNET | arb-deep-014 s2 | 0.272 | 0.000 | 0.272 |
| SONNET | arb-deep-014 s3 | 0.000 | 0.000 | 0.000 |
| SONNET | arb-deep-015 s1 | 0.135 | 0.000 | 0.135 |
| SONNET | arb-deep-015 s2 | 0.089 | 0.000 | 0.089 |
| SONNET | arb-deep-015 s3 | 0.059 | 0.000 | 0.059 |
| SONNET | arb-deep-018 s1 | 0.116 | 0.000 | 0.116 |
| SONNET | arb-deep-018 s2 | 0.062 | 0.000 | 0.062 |
| SONNET | arb-deep-018 s3 | 0.140 | 0.000 | 0.140 |
| SONNET | arb-deep-019 s1 | 0.249 | 0.000 | 0.249 |
| SONNET | arb-deep-019 s2 | 0.218 | 0.000 | 0.218 |
| SONNET | arb-deep-019 s3 | 0.234 | 0.000 | 0.234 |
| SONNET | arb-wide-001 s1 | 0.087 | 0.000 | 0.087 |
| SONNET | arb-wide-001 s2 | 0.139 | 0.000 | 0.139 |
| SONNET | arb-wide-001 s3 | 0.090 | 0.000 | 0.090 |
| SONNET | arb-wide-005 s1 | 0.083 | 0.000 | 0.083 |
| SONNET | arb-wide-005 s2 | 0.055 | 0.000 | 0.055 |
| SONNET | arb-wide-005 s3 | 0.078 | 0.000 | 0.078 |
| SONNET | arb-wide-007 s1 | 0.081 | 0.000 | 0.081 |
| SONNET | arb-wide-007 s2 | 0.077 | 0.000 | 0.077 |
| SONNET | arb-wide-007 s3 | 0.096 | 0.000 | 0.096 |
| SONNET | arb-wide-008 s1 | 0.071 | 0.000 | 0.071 |
| SONNET | arb-wide-008 s2 | 0.055 | 0.000 | 0.055 |
| SONNET | arb-wide-008 s3 | 0.053 | 0.000 | 0.053 |
| SONNET | arb-wide-011 s1 | 0.105 | 0.000 | 0.105 |
| SONNET | arb-wide-011 s2 | 0.130 | 0.000 | 0.130 |
| SONNET | arb-wide-011 s3 | 0.106 | 0.000 | 0.106 |
| SONNET | arb-wide-012 s1 | 0.085 | 0.000 | 0.085 |
| SONNET | arb-wide-012 s2 | 0.089 | 0.000 | 0.089 |
| SONNET | arb-wide-012 s3 | 0.088 | 0.000 | 0.088 |
| SONNET | arb-wide-016 s1 | 0.050 | 0.000 | 0.050 |
| SONNET | arb-wide-016 s2 | 0.070 | 0.000 | 0.070 |
| SONNET | arb-wide-016 s3 | 0.068 | 0.000 | 0.068 |
| SONNET | arb-wide-017 s1 | 0.093 | 0.000 | 0.093 |
| SONNET | arb-wide-017 s2 | 0.099 | 0.000 | 0.099 |
| SONNET | arb-wide-017 s3 | 0.080 | 0.000 | 0.080 |
| SONNET | arb-wide-018 s1 | 0.077 | 0.000 | 0.077 |
| SONNET | arb-wide-018 s2 | 0.059 | 0.000 | 0.059 |
| SONNET | arb-wide-018 s3 | 0.060 | 0.000 | 0.060 |
| SONNET | arb-wide-020 s1 | 0.072 | 0.000 | 0.072 |
| SONNET | arb-wide-020 s2 | 0.063 | 0.000 | 0.063 |
| SONNET | arb-wide-020 s3 | 0.071 | 0.000 | 0.071 |
| SONNET+TH-112 | arb-deep-001 s1 | 0.082 | 0.161 | 0.244 |
| SONNET+TH-112 | arb-deep-001 s2 | 0.074 | 0.067 | 0.142 |
| SONNET+TH-112 | arb-deep-001 s3 | 0.093 | 0.087 | 0.180 |
| SONNET+TH-112 | arb-deep-002 s1 | 0.171 | 0.541 | 0.712 |
| SONNET+TH-112 | arb-deep-002 s2 | 0.159 | 0.160 | 0.319 |
| SONNET+TH-112 | arb-deep-002 s3 | 0.000 | 0.095 | 0.095 |
| SONNET+TH-112 | arb-deep-004 s1 | 0.223 | 0.258 | 0.481 |
| SONNET+TH-112 | arb-deep-004 s2 | 0.201 | 0.113 | 0.313 |
| SONNET+TH-112 | arb-deep-004 s3 | 0.212 | 0.184 | 0.396 |
| SONNET+TH-112 | arb-deep-006 s1 | 0.232 | 0.230 | 0.462 |
| SONNET+TH-112 | arb-deep-006 s2 | 0.149 | 0.233 | 0.381 |
| SONNET+TH-112 | arb-deep-006 s3 | 0.094 | 0.167 | 0.261 |
| SONNET+TH-112 | arb-deep-007 s1 | 0.132 | 0.097 | 0.229 |
| SONNET+TH-112 | arb-deep-007 s2 | 0.136 | 0.134 | 0.270 |
| SONNET+TH-112 | arb-deep-007 s3 | 0.106 | 0.097 | 0.202 |
| SONNET+TH-112 | arb-deep-012 s1 | 0.200 | 0.203 | 0.403 |
| SONNET+TH-112 | arb-deep-012 s2 | 0.193 | 0.122 | 0.315 |
| SONNET+TH-112 | arb-deep-012 s3 | 0.235 | 0.204 | 0.439 |
| SONNET+TH-112 | arb-deep-014 s1 | 0.198 | 0.210 | 0.408 |
| SONNET+TH-112 | arb-deep-014 s2 | 0.228 | 0.258 | 0.486 |
| SONNET+TH-112 | arb-deep-014 s3 | 0.216 | 0.244 | 0.460 |
| SONNET+TH-112 | arb-deep-015 s1 | 0.106 | 0.179 | 0.285 |
| SONNET+TH-112 | arb-deep-015 s2 | 0.131 | 0.184 | 0.315 |
| SONNET+TH-112 | arb-deep-015 s3 | 0.083 | 0.146 | 0.229 |
| SONNET+TH-112 | arb-deep-018 s1 | 0.126 | 0.150 | 0.276 |
| SONNET+TH-112 | arb-deep-018 s2 | 0.088 | 0.133 | 0.221 |
| SONNET+TH-112 | arb-deep-018 s3 | 0.077 | 0.120 | 0.197 |
| SONNET+TH-112 | arb-deep-019 s1 | 0.199 | 0.122 | 0.321 |
| SONNET+TH-112 | arb-deep-019 s2 | 0.285 | 0.106 | 0.391 |
| SONNET+TH-112 | arb-deep-019 s3 | 0.219 | 0.498 | 0.717 |
| SONNET+TH-112 | arb-wide-001 s1 | 0.103 | 0.179 | 0.281 |
| SONNET+TH-112 | arb-wide-001 s2 | 0.085 | 0.073 | 0.157 |
| SONNET+TH-112 | arb-wide-001 s3 | 0.105 | 0.103 | 0.208 |
| SONNET+TH-112 | arb-wide-005 s1 | 0.075 | 0.114 | 0.189 |
| SONNET+TH-112 | arb-wide-005 s2 | 0.080 | 0.109 | 0.189 |
| SONNET+TH-112 | arb-wide-005 s3 | 0.081 | 0.088 | 0.168 |
| SONNET+TH-112 | arb-wide-007 s1 | 0.091 | 0.134 | 0.225 |
| SONNET+TH-112 | arb-wide-007 s2 | 0.084 | 0.131 | 0.214 |
| SONNET+TH-112 | arb-wide-007 s3 | 0.075 | 0.144 | 0.219 |
| SONNET+TH-112 | arb-wide-008 s1 | 0.126 | 0.249 | 0.375 |
| SONNET+TH-112 | arb-wide-008 s2 | 0.125 | 0.184 | 0.309 |
| SONNET+TH-112 | arb-wide-008 s3 | 0.101 | 0.578 | 0.679 |
| SONNET+TH-112 | arb-wide-011 s1 | 0.121 | 0.109 | 0.231 |
| SONNET+TH-112 | arb-wide-011 s2 | 0.104 | 0.169 | 0.273 |
| SONNET+TH-112 | arb-wide-011 s3 | 0.133 | 0.181 | 0.314 |
| SONNET+TH-112 | arb-wide-012 s1 | 0.089 | 0.149 | 0.238 |
| SONNET+TH-112 | arb-wide-012 s2 | 0.109 | 0.151 | 0.260 |
| SONNET+TH-112 | arb-wide-012 s3 | 0.091 | 0.183 | 0.274 |
| SONNET+TH-112 | arb-wide-016 s1 | 0.077 | 0.093 | 0.170 |
| SONNET+TH-112 | arb-wide-016 s2 | 0.075 | 0.104 | 0.179 |
| SONNET+TH-112 | arb-wide-016 s3 | 0.084 | 0.053 | 0.137 |
| SONNET+TH-112 | arb-wide-017 s1 | 0.080 | 0.203 | 0.283 |
| SONNET+TH-112 | arb-wide-017 s2 | 0.083 | 0.170 | 0.253 |
| SONNET+TH-112 | arb-wide-017 s3 | 0.065 | 0.194 | 0.260 |
| SONNET+TH-112 | arb-wide-018 s1 | 0.096 | 0.453 | 0.549 |
| SONNET+TH-112 | arb-wide-018 s2 | 0.077 | 0.239 | 0.317 |
| SONNET+TH-112 | arb-wide-018 s3 | 0.061 | 0.336 | 0.396 |
| SONNET+TH-112 | arb-wide-020 s1 | 0.101 | 0.133 | 0.234 |
| SONNET+TH-112 | arb-wide-020 s2 | 0.077 | 0.121 | 0.198 |
| SONNET+TH-112 | arb-wide-020 s3 | 0.097 | 0.190 | 0.287 |
| SONNET+TH-114 | arb-deep-001 s1 | 0.082 | 0.031 | 0.113 |
| SONNET+TH-114 | arb-deep-001 s2 | 0.072 | 0.025 | 0.097 |
| SONNET+TH-114 | arb-deep-001 s3 | 0.095 | 0.021 | 0.116 |
| SONNET+TH-114 | arb-deep-002 s1 | 0.123 | 0.078 | 0.201 |
| SONNET+TH-114 | arb-deep-002 s2 | 0.238 | 0.138 | 0.376 |
| SONNET+TH-114 | arb-deep-002 s3 | 0.000 | 0.163 | 0.163 |
| SONNET+TH-114 | arb-deep-004 s1 | 0.244 | 0.137 | 0.381 |
| SONNET+TH-114 | arb-deep-004 s2 | 0.159 | 0.116 | 0.276 |
| SONNET+TH-114 | arb-deep-004 s3 | 0.202 | 0.165 | 0.367 |
| SONNET+TH-114 | arb-deep-006 s1 | 0.144 | 0.140 | 0.284 |
| SONNET+TH-114 | arb-deep-006 s2 | 0.162 | 0.091 | 0.253 |
| SONNET+TH-114 | arb-deep-006 s3 | 0.195 | 0.304 | 0.499 |
| SONNET+TH-114 | arb-deep-007 s1 | 0.097 | 0.089 | 0.186 |
| SONNET+TH-114 | arb-deep-007 s2 | 0.104 | 0.084 | 0.187 |
| SONNET+TH-114 | arb-deep-007 s3 | 0.118 | 0.120 | 0.237 |
| SONNET+TH-114 | arb-deep-012 s1 | 0.114 | 0.037 | 0.151 |
| SONNET+TH-114 | arb-deep-012 s2 | 0.173 | 0.104 | 0.277 |
| SONNET+TH-114 | arb-deep-012 s3 | 0.216 | 0.047 | 0.263 |
| SONNET+TH-114 | arb-deep-014 s1 | 0.222 | 0.250 | 0.473 |
| SONNET+TH-114 | arb-deep-014 s2 | 0.200 | 0.282 | 0.482 |
| SONNET+TH-114 | arb-deep-014 s3 | 0.217 | 0.114 | 0.331 |
| SONNET+TH-114 | arb-deep-015 s1 | 0.086 | 0.063 | 0.148 |
| SONNET+TH-114 | arb-deep-015 s2 | 0.075 | 0.068 | 0.142 |
| SONNET+TH-114 | arb-deep-015 s3 | 0.077 | 0.102 | 0.179 |
| SONNET+TH-114 | arb-deep-018 s1 | 0.104 | 0.041 | 0.145 |
| SONNET+TH-114 | arb-deep-018 s2 | 0.072 | 0.030 | 0.102 |
| SONNET+TH-114 | arb-deep-018 s3 | 0.090 | 0.036 | 0.125 |
| SONNET+TH-114 | arb-deep-019 s1 | 0.189 | 0.056 | 0.245 |
| SONNET+TH-114 | arb-deep-019 s2 | 0.208 | 0.095 | 0.303 |
| SONNET+TH-114 | arb-deep-019 s3 | 0.157 | 0.089 | 0.245 |
| SONNET+TH-114 | arb-wide-001 s1 | 0.114 | 0.044 | 0.159 |
| SONNET+TH-114 | arb-wide-001 s2 | 0.146 | 0.132 | 0.278 |
| SONNET+TH-114 | arb-wide-001 s3 | 0.135 | 0.150 | 0.285 |
| SONNET+TH-114 | arb-wide-005 s1 | 0.102 | 0.186 | 0.288 |
| SONNET+TH-114 | arb-wide-005 s2 | 0.072 | 0.081 | 0.153 |
| SONNET+TH-114 | arb-wide-005 s3 | 0.098 | 0.151 | 0.249 |
| SONNET+TH-114 | arb-wide-007 s1 | 0.120 | 0.156 | 0.276 |
| SONNET+TH-114 | arb-wide-007 s2 | 0.134 | 0.202 | 0.336 |
| SONNET+TH-114 | arb-wide-007 s3 | 0.098 | 0.135 | 0.233 |
| SONNET+TH-114 | arb-wide-008 s1 | 0.082 | 0.117 | 0.199 |
| SONNET+TH-114 | arb-wide-008 s2 | 0.127 | 0.144 | 0.271 |
| SONNET+TH-114 | arb-wide-008 s3 | 0.126 | 0.074 | 0.199 |
| SONNET+TH-114 | arb-wide-011 s1 | 0.143 | 0.128 | 0.271 |
| SONNET+TH-114 | arb-wide-011 s2 | 0.108 | 0.052 | 0.160 |
| SONNET+TH-114 | arb-wide-011 s3 | 0.101 | 0.077 | 0.177 |
| SONNET+TH-114 | arb-wide-012 s1 | 0.100 | 0.074 | 0.174 |
| SONNET+TH-114 | arb-wide-012 s2 | 0.092 | 0.086 | 0.178 |
| SONNET+TH-114 | arb-wide-012 s3 | 0.096 | 0.079 | 0.175 |
| SONNET+TH-114 | arb-wide-016 s1 | 0.071 | 0.065 | 0.136 |
| SONNET+TH-114 | arb-wide-016 s2 | 0.085 | 0.115 | 0.201 |
| SONNET+TH-114 | arb-wide-016 s3 | 0.086 | 0.141 | 0.227 |
| SONNET+TH-114 | arb-wide-017 s1 | 0.106 | 0.124 | 0.230 |
| SONNET+TH-114 | arb-wide-017 s2 | 0.112 | 0.186 | 0.299 |
| SONNET+TH-114 | arb-wide-017 s3 | 0.088 | 0.134 | 0.223 |
| SONNET+TH-114 | arb-wide-018 s1 | 0.110 | 0.131 | 0.241 |
| SONNET+TH-114 | arb-wide-018 s2 | 0.135 | 0.174 | 0.310 |
| SONNET+TH-114 | arb-wide-018 s3 | 0.064 | 0.055 | 0.118 |
| SONNET+TH-114 | arb-wide-020 s1 | 0.105 | 0.131 | 0.236 |
| SONNET+TH-114 | arb-wide-020 s2 | 0.111 | 0.093 | 0.204 |
| SONNET+TH-114 | arb-wide-020 s3 | 0.086 | 0.078 | 0.163 |
| SONNET+TH-115 | arb-deep-001 s1 | 0.087 | 0.020 | 0.106 |
| SONNET+TH-115 | arb-deep-001 s2 | 0.064 | 0.013 | 0.078 |
| SONNET+TH-115 | arb-deep-001 s3 | 0.101 | 0.025 | 0.127 |
| SONNET+TH-115 | arb-deep-002 s1 | 0.149 | 0.037 | 0.187 |
| SONNET+TH-115 | arb-deep-002 s2 | 0.116 | 0.028 | 0.144 |
| SONNET+TH-115 | arb-deep-002 s3 | 0.119 | 0.027 | 0.146 |
| SONNET+TH-115 | arb-deep-004 s1 | 0.140 | 0.045 | 0.185 |
| SONNET+TH-115 | arb-deep-004 s2 | 0.205 | 0.018 | 0.223 |
| SONNET+TH-115 | arb-deep-004 s3 | 0.219 | 0.162 | 0.381 |
| SONNET+TH-115 | arb-deep-006 s1 | 0.183 | 0.035 | 0.218 |
| SONNET+TH-115 | arb-deep-006 s2 | 0.108 | 0.028 | 0.136 |
| SONNET+TH-115 | arb-deep-006 s3 | 0.131 | 0.347 | 0.478 |
| SONNET+TH-115 | arb-deep-007 s1 | 0.128 | 0.019 | 0.147 |
| SONNET+TH-115 | arb-deep-007 s2 | 0.170 | 0.023 | 0.193 |
| SONNET+TH-115 | arb-deep-007 s3 | 0.123 | 0.019 | 0.141 |
| SONNET+TH-115 | arb-deep-012 s1 | 0.148 | 0.038 | 0.187 |
| SONNET+TH-115 | arb-deep-012 s2 | 0.210 | 0.044 | 0.254 |
| SONNET+TH-115 | arb-deep-012 s3 | 0.180 | 0.101 | 0.281 |
| SONNET+TH-115 | arb-deep-014 s1 | 0.337 | 0.517 | 0.854 |
| SONNET+TH-115 | arb-deep-014 s2 | 0.198 | 0.212 | 0.409 |
| SONNET+TH-115 | arb-deep-014 s3 | 0.000 | 0.099 | 0.099 |
| SONNET+TH-115 | arb-deep-015 s1 | 0.105 | 0.014 | 0.119 |
| SONNET+TH-115 | arb-deep-015 s2 | 0.129 | 0.021 | 0.150 |
| SONNET+TH-115 | arb-deep-015 s3 | 0.085 | 0.012 | 0.097 |
| SONNET+TH-115 | arb-deep-018 s1 | 0.115 | 0.021 | 0.136 |
| SONNET+TH-115 | arb-deep-018 s2 | 0.093 | 0.014 | 0.107 |
| SONNET+TH-115 | arb-deep-018 s3 | 0.093 | 0.017 | 0.110 |
| SONNET+TH-115 | arb-deep-019 s1 | 0.228 | 0.099 | 0.326 |
| SONNET+TH-115 | arb-deep-019 s2 | 0.206 | 0.060 | 0.266 |
| SONNET+TH-115 | arb-deep-019 s3 | 0.241 | 0.055 | 0.296 |
| SONNET+TH-115 | arb-wide-001 s1 | 0.064 | 0.017 | 0.080 |
| SONNET+TH-115 | arb-wide-001 s2 | 0.060 | 0.012 | 0.073 |
| SONNET+TH-115 | arb-wide-001 s3 | 0.056 | 0.019 | 0.075 |
| SONNET+TH-115 | arb-wide-005 s1 | 0.054 | 0.017 | 0.070 |
| SONNET+TH-115 | arb-wide-005 s2 | 0.058 | 0.017 | 0.075 |
| SONNET+TH-115 | arb-wide-005 s3 | 0.051 | 0.051 | 0.101 |
| SONNET+TH-115 | arb-wide-007 s1 | 0.049 | 0.024 | 0.073 |
| SONNET+TH-115 | arb-wide-007 s2 | 0.048 | 0.025 | 0.073 |
| SONNET+TH-115 | arb-wide-007 s3 | 0.039 | 0.033 | 0.071 |
| SONNET+TH-115 | arb-wide-008 s1 | 0.064 | 0.052 | 0.116 |
| SONNET+TH-115 | arb-wide-008 s2 | 0.087 | 0.097 | 0.184 |
| SONNET+TH-115 | arb-wide-008 s3 | 0.070 | 0.028 | 0.098 |
| SONNET+TH-115 | arb-wide-011 s1 | 0.104 | 0.040 | 0.143 |
| SONNET+TH-115 | arb-wide-011 s2 | 0.116 | 0.039 | 0.154 |
| SONNET+TH-115 | arb-wide-011 s3 | 0.058 | 0.030 | 0.088 |
| SONNET+TH-115 | arb-wide-012 s1 | 0.102 | 0.035 | 0.138 |
| SONNET+TH-115 | arb-wide-012 s2 | 0.056 | 0.027 | 0.083 |
| SONNET+TH-115 | arb-wide-012 s3 | 0.047 | 0.028 | 0.076 |
| SONNET+TH-115 | arb-wide-016 s1 | 0.051 | 0.060 | 0.111 |
| SONNET+TH-115 | arb-wide-016 s2 | 0.102 | 0.041 | 0.143 |
| SONNET+TH-115 | arb-wide-016 s3 | 0.106 | 0.026 | 0.133 |
| SONNET+TH-115 | arb-wide-017 s1 | 0.098 | 0.025 | 0.123 |
| SONNET+TH-115 | arb-wide-017 s2 | 0.098 | 0.027 | 0.126 |
| SONNET+TH-115 | arb-wide-017 s3 | 0.088 | 0.029 | 0.117 |
| SONNET+TH-115 | arb-wide-018 s1 | 0.059 | 0.057 | 0.116 |
| SONNET+TH-115 | arb-wide-018 s2 | 0.045 | 0.092 | 0.138 |
| SONNET+TH-115 | arb-wide-018 s3 | 0.056 | 0.070 | 0.126 |
| SONNET+TH-115 | arb-wide-020 s1 | 0.056 | 0.027 | 0.083 |
| SONNET+TH-115 | arb-wide-020 s2 | 0.093 | 0.037 | 0.130 |
| SONNET+TH-115 | arb-wide-020 s3 | 0.053 | 0.032 | 0.085 |

## Gold in output vs gold submitted (post hoc, checker side)

Gold ids seen in the output / gold ids total, and submitted / total, per session. Tool arms count the tool's own output (sentinel results); the SONNET control counts any lit_search output.

| arm | task | seen | submitted | seen, not submitted |
| --- | --- | ---: | ---: | ---: |
| SONNET | arb-deep-001 s1 | 1/1 | 1/1 | 0 |
| SONNET | arb-deep-001 s2 | 1/1 | 1/1 | 0 |
| SONNET | arb-deep-001 s3 | 1/1 | 1/1 | 0 |
| SONNET | arb-deep-002 s1 | 1/1 | 0/1 | 1 |
| SONNET | arb-deep-002 s2 | 0/1 | 0/1 | 0 |
| SONNET | arb-deep-002 s3 | 0/1 | 0/1 | 0 |
| SONNET | arb-deep-004 s1 | 0/1 | 0/1 | 0 |
| SONNET | arb-deep-004 s2 | 0/1 | 0/1 | 0 |
| SONNET | arb-deep-004 s3 | 0/1 | 0/1 | 0 |
| SONNET | arb-deep-006 s1 | 1/1 | 0/1 | 1 |
| SONNET | arb-deep-006 s2 | 0/1 | 0/1 | 0 |
| SONNET | arb-deep-006 s3 | 1/1 | 0/1 | 1 |
| SONNET | arb-deep-007 s1 | 1/1 | 0/1 | 1 |
| SONNET | arb-deep-007 s2 | 1/1 | 1/1 | 0 |
| SONNET | arb-deep-007 s3 | 1/1 | 1/1 | 0 |
| SONNET | arb-deep-012 s1 | 1/1 | 1/1 | 0 |
| SONNET | arb-deep-012 s2 | 0/1 | 0/1 | 0 |
| SONNET | arb-deep-012 s3 | 0/1 | 0/1 | 0 |
| SONNET | arb-deep-014 s1 | 0/1 | 0/1 | 0 |
| SONNET | arb-deep-014 s2 | 0/1 | 0/1 | 0 |
| SONNET | arb-deep-014 s3 | 0/1 | 0/1 | 0 |
| SONNET | arb-deep-015 s1 | 1/1 | 1/1 | 0 |
| SONNET | arb-deep-015 s2 | 1/1 | 1/1 | 0 |
| SONNET | arb-deep-015 s3 | 1/1 | 1/1 | 0 |
| SONNET | arb-deep-018 s1 | 0/1 | 0/1 | 0 |
| SONNET | arb-deep-018 s2 | 0/1 | 0/1 | 0 |
| SONNET | arb-deep-018 s3 | 0/1 | 0/1 | 0 |
| SONNET | arb-deep-019 s1 | 0/1 | 0/1 | 0 |
| SONNET | arb-deep-019 s2 | 0/1 | 0/1 | 0 |
| SONNET | arb-deep-019 s3 | 0/1 | 0/1 | 0 |
| SONNET | arb-wide-001 s1 | 0/6 | 0/6 | 0 |
| SONNET | arb-wide-001 s2 | 1/6 | 1/6 | 0 |
| SONNET | arb-wide-001 s3 | 1/6 | 1/6 | 0 |
| SONNET | arb-wide-005 s1 | 3/20 | 3/20 | 0 |
| SONNET | arb-wide-005 s2 | 2/20 | 2/20 | 0 |
| SONNET | arb-wide-005 s3 | 2/20 | 2/20 | 0 |
| SONNET | arb-wide-007 s1 | 0/8 | 0/8 | 0 |
| SONNET | arb-wide-007 s2 | 0/8 | 0/8 | 0 |
| SONNET | arb-wide-007 s3 | 0/8 | 0/8 | 0 |
| SONNET | arb-wide-008 s1 | 2/4 | 2/4 | 0 |
| SONNET | arb-wide-008 s2 | 1/4 | 1/4 | 0 |
| SONNET | arb-wide-008 s3 | 2/4 | 2/4 | 0 |
| SONNET | arb-wide-011 s1 | 1/3 | 1/3 | 0 |
| SONNET | arb-wide-011 s2 | 1/3 | 1/3 | 0 |
| SONNET | arb-wide-011 s3 | 1/3 | 1/3 | 0 |
| SONNET | arb-wide-012 s1 | 1/8 | 1/8 | 0 |
| SONNET | arb-wide-012 s2 | 3/8 | 3/8 | 0 |
| SONNET | arb-wide-012 s3 | 1/8 | 1/8 | 0 |
| SONNET | arb-wide-016 s1 | 0/26 | 2/26 | 0 |
| SONNET | arb-wide-016 s2 | 1/26 | 1/26 | 0 |
| SONNET | arb-wide-016 s3 | 4/26 | 3/26 | 1 |
| SONNET | arb-wide-017 s1 | 4/18 | 4/18 | 0 |
| SONNET | arb-wide-017 s2 | 5/18 | 5/18 | 0 |
| SONNET | arb-wide-017 s3 | 5/18 | 5/18 | 0 |
| SONNET | arb-wide-018 s1 | 1/3 | 1/3 | 0 |
| SONNET | arb-wide-018 s2 | 0/3 | 0/3 | 0 |
| SONNET | arb-wide-018 s3 | 0/3 | 0/3 | 0 |
| SONNET | arb-wide-020 s1 | 8/22 | 8/22 | 0 |
| SONNET | arb-wide-020 s2 | 3/22 | 4/22 | 0 |
| SONNET | arb-wide-020 s3 | 4/22 | 5/22 | 0 |
| SONNET+TH-112 | arb-deep-001 s1 | 1/1 | 1/1 | 0 |
| SONNET+TH-112 | arb-deep-001 s2 | 1/1 | 1/1 | 0 |
| SONNET+TH-112 | arb-deep-001 s3 | 1/1 | 1/1 | 0 |
| SONNET+TH-112 | arb-deep-002 s1 | 0/1 | 0/1 | 0 |
| SONNET+TH-112 | arb-deep-002 s2 | 0/1 | 0/1 | 0 |
| SONNET+TH-112 | arb-deep-002 s3 | 0/1 | 0/1 | 0 |
| SONNET+TH-112 | arb-deep-004 s1 | 0/1 | 0/1 | 0 |
| SONNET+TH-112 | arb-deep-004 s2 | 0/1 | 0/1 | 0 |
| SONNET+TH-112 | arb-deep-004 s3 | 0/1 | 0/1 | 0 |
| SONNET+TH-112 | arb-deep-006 s1 | 0/1 | 0/1 | 0 |
| SONNET+TH-112 | arb-deep-006 s2 | 0/1 | 0/1 | 0 |
| SONNET+TH-112 | arb-deep-006 s3 | 1/1 | 0/1 | 1 |
| SONNET+TH-112 | arb-deep-007 s1 | 0/1 | 0/1 | 0 |
| SONNET+TH-112 | arb-deep-007 s2 | 0/1 | 0/1 | 0 |
| SONNET+TH-112 | arb-deep-007 s3 | 0/1 | 0/1 | 0 |
| SONNET+TH-112 | arb-deep-012 s1 | 0/1 | 0/1 | 0 |
| SONNET+TH-112 | arb-deep-012 s2 | 0/1 | 1/1 | 0 |
| SONNET+TH-112 | arb-deep-012 s3 | 0/1 | 0/1 | 0 |
| SONNET+TH-112 | arb-deep-014 s1 | 0/1 | 0/1 | 0 |
| SONNET+TH-112 | arb-deep-014 s2 | 0/1 | 0/1 | 0 |
| SONNET+TH-112 | arb-deep-014 s3 | 0/1 | 0/1 | 0 |
| SONNET+TH-112 | arb-deep-015 s1 | 1/1 | 1/1 | 0 |
| SONNET+TH-112 | arb-deep-015 s2 | 0/1 | 1/1 | 0 |
| SONNET+TH-112 | arb-deep-015 s3 | 1/1 | 1/1 | 0 |
| SONNET+TH-112 | arb-deep-018 s1 | 0/1 | 0/1 | 0 |
| SONNET+TH-112 | arb-deep-018 s2 | 0/1 | 0/1 | 0 |
| SONNET+TH-112 | arb-deep-018 s3 | 0/1 | 0/1 | 0 |
| SONNET+TH-112 | arb-deep-019 s1 | 0/1 | 0/1 | 0 |
| SONNET+TH-112 | arb-deep-019 s2 | 0/1 | 0/1 | 0 |
| SONNET+TH-112 | arb-deep-019 s3 | 0/1 | 0/1 | 0 |
| SONNET+TH-112 | arb-wide-001 s1 | 0/6 | 0/6 | 0 |
| SONNET+TH-112 | arb-wide-001 s2 | 0/6 | 0/6 | 0 |
| SONNET+TH-112 | arb-wide-001 s3 | 1/6 | 1/6 | 0 |
| SONNET+TH-112 | arb-wide-005 s1 | 0/20 | 2/20 | 0 |
| SONNET+TH-112 | arb-wide-005 s2 | 2/20 | 5/20 | 0 |
| SONNET+TH-112 | arb-wide-005 s3 | 1/20 | 1/20 | 0 |
| SONNET+TH-112 | arb-wide-007 s1 | 0/8 | 1/8 | 0 |
| SONNET+TH-112 | arb-wide-007 s2 | 0/8 | 0/8 | 0 |
| SONNET+TH-112 | arb-wide-007 s3 | 0/8 | 0/8 | 0 |
| SONNET+TH-112 | arb-wide-008 s1 | 2/4 | 2/4 | 0 |
| SONNET+TH-112 | arb-wide-008 s2 | 2/4 | 2/4 | 0 |
| SONNET+TH-112 | arb-wide-008 s3 | 2/4 | 2/4 | 0 |
| SONNET+TH-112 | arb-wide-011 s1 | 0/3 | 0/3 | 0 |
| SONNET+TH-112 | arb-wide-011 s2 | 0/3 | 1/3 | 0 |
| SONNET+TH-112 | arb-wide-011 s3 | 0/3 | 0/3 | 0 |
| SONNET+TH-112 | arb-wide-012 s1 | 2/8 | 2/8 | 0 |
| SONNET+TH-112 | arb-wide-012 s2 | 2/8 | 2/8 | 0 |
| SONNET+TH-112 | arb-wide-012 s3 | 1/8 | 2/8 | 0 |
| SONNET+TH-112 | arb-wide-016 s1 | 1/26 | 0/26 | 1 |
| SONNET+TH-112 | arb-wide-016 s2 | 2/26 | 2/26 | 0 |
| SONNET+TH-112 | arb-wide-016 s3 | 1/26 | 1/26 | 1 |
| SONNET+TH-112 | arb-wide-017 s1 | 2/18 | 4/18 | 0 |
| SONNET+TH-112 | arb-wide-017 s2 | 2/18 | 3/18 | 0 |
| SONNET+TH-112 | arb-wide-017 s3 | 2/18 | 4/18 | 0 |
| SONNET+TH-112 | arb-wide-018 s1 | 0/3 | 0/3 | 0 |
| SONNET+TH-112 | arb-wide-018 s2 | 0/3 | 0/3 | 0 |
| SONNET+TH-112 | arb-wide-018 s3 | 0/3 | 0/3 | 0 |
| SONNET+TH-112 | arb-wide-020 s1 | 2/22 | 5/22 | 0 |
| SONNET+TH-112 | arb-wide-020 s2 | 4/22 | 6/22 | 0 |
| SONNET+TH-112 | arb-wide-020 s3 | 3/22 | 5/22 | 1 |
| SONNET+TH-114 | arb-deep-001 s1 | 1/1 | 1/1 | 0 |
| SONNET+TH-114 | arb-deep-001 s2 | 1/1 | 1/1 | 0 |
| SONNET+TH-114 | arb-deep-001 s3 | 1/1 | 1/1 | 0 |
| SONNET+TH-114 | arb-deep-002 s1 | 0/1 | 0/1 | 0 |
| SONNET+TH-114 | arb-deep-002 s2 | 0/1 | 0/1 | 0 |
| SONNET+TH-114 | arb-deep-002 s3 | 0/1 | 0/1 | 0 |
| SONNET+TH-114 | arb-deep-004 s1 | 0/1 | 0/1 | 0 |
| SONNET+TH-114 | arb-deep-004 s2 | 0/1 | 0/1 | 0 |
| SONNET+TH-114 | arb-deep-004 s3 | 0/1 | 0/1 | 0 |
| SONNET+TH-114 | arb-deep-006 s1 | 0/1 | 0/1 | 0 |
| SONNET+TH-114 | arb-deep-006 s2 | 0/1 | 0/1 | 0 |
| SONNET+TH-114 | arb-deep-006 s3 | 0/1 | 0/1 | 0 |
| SONNET+TH-114 | arb-deep-007 s1 | 0/1 | 0/1 | 0 |
| SONNET+TH-114 | arb-deep-007 s2 | 0/1 | 0/1 | 0 |
| SONNET+TH-114 | arb-deep-007 s3 | 1/1 | 1/1 | 0 |
| SONNET+TH-114 | arb-deep-012 s1 | 1/1 | 1/1 | 0 |
| SONNET+TH-114 | arb-deep-012 s2 | 1/1 | 1/1 | 0 |
| SONNET+TH-114 | arb-deep-012 s3 | 0/1 | 0/1 | 0 |
| SONNET+TH-114 | arb-deep-014 s1 | 1/1 | 0/1 | 1 |
| SONNET+TH-114 | arb-deep-014 s2 | 1/1 | 0/1 | 1 |
| SONNET+TH-114 | arb-deep-014 s3 | 0/1 | 1/1 | 0 |
| SONNET+TH-114 | arb-deep-015 s1 | 1/1 | 1/1 | 0 |
| SONNET+TH-114 | arb-deep-015 s2 | 1/1 | 1/1 | 0 |
| SONNET+TH-114 | arb-deep-015 s3 | 1/1 | 1/1 | 0 |
| SONNET+TH-114 | arb-deep-018 s1 | 0/1 | 0/1 | 0 |
| SONNET+TH-114 | arb-deep-018 s2 | 0/1 | 0/1 | 0 |
| SONNET+TH-114 | arb-deep-018 s3 | 0/1 | 0/1 | 0 |
| SONNET+TH-114 | arb-deep-019 s1 | 0/1 | 0/1 | 0 |
| SONNET+TH-114 | arb-deep-019 s2 | 0/1 | 0/1 | 0 |
| SONNET+TH-114 | arb-deep-019 s3 | 0/1 | 0/1 | 0 |
| SONNET+TH-114 | arb-wide-001 s1 | 1/6 | 1/6 | 0 |
| SONNET+TH-114 | arb-wide-001 s2 | 0/6 | 0/6 | 0 |
| SONNET+TH-114 | arb-wide-001 s3 | 2/6 | 0/6 | 2 |
| SONNET+TH-114 | arb-wide-005 s1 | 1/20 | 1/20 | 0 |
| SONNET+TH-114 | arb-wide-005 s2 | 1/20 | 1/20 | 0 |
| SONNET+TH-114 | arb-wide-005 s3 | 2/20 | 2/20 | 0 |
| SONNET+TH-114 | arb-wide-007 s1 | 0/8 | 0/8 | 0 |
| SONNET+TH-114 | arb-wide-007 s2 | 0/8 | 0/8 | 0 |
| SONNET+TH-114 | arb-wide-007 s3 | 0/8 | 0/8 | 0 |
| SONNET+TH-114 | arb-wide-008 s1 | 2/4 | 2/4 | 0 |
| SONNET+TH-114 | arb-wide-008 s2 | 2/4 | 2/4 | 0 |
| SONNET+TH-114 | arb-wide-008 s3 | 2/4 | 2/4 | 0 |
| SONNET+TH-114 | arb-wide-011 s1 | 0/3 | 1/3 | 0 |
| SONNET+TH-114 | arb-wide-011 s2 | 0/3 | 0/3 | 0 |
| SONNET+TH-114 | arb-wide-011 s3 | 0/3 | 0/3 | 0 |
| SONNET+TH-114 | arb-wide-012 s1 | 0/8 | 0/8 | 0 |
| SONNET+TH-114 | arb-wide-012 s2 | 1/8 | 1/8 | 0 |
| SONNET+TH-114 | arb-wide-012 s3 | 1/8 | 1/8 | 0 |
| SONNET+TH-114 | arb-wide-016 s1 | 0/26 | 0/26 | 0 |
| SONNET+TH-114 | arb-wide-016 s2 | 2/26 | 2/26 | 0 |
| SONNET+TH-114 | arb-wide-016 s3 | 1/26 | 1/26 | 0 |
| SONNET+TH-114 | arb-wide-017 s1 | 2/18 | 2/18 | 0 |
| SONNET+TH-114 | arb-wide-017 s2 | 2/18 | 2/18 | 0 |
| SONNET+TH-114 | arb-wide-017 s3 | 1/18 | 1/18 | 0 |
| SONNET+TH-114 | arb-wide-018 s1 | 0/3 | 0/3 | 0 |
| SONNET+TH-114 | arb-wide-018 s2 | 1/3 | 1/3 | 0 |
| SONNET+TH-114 | arb-wide-018 s3 | 0/3 | 0/3 | 0 |
| SONNET+TH-114 | arb-wide-020 s1 | 4/22 | 4/22 | 0 |
| SONNET+TH-114 | arb-wide-020 s2 | 4/22 | 5/22 | 0 |
| SONNET+TH-114 | arb-wide-020 s3 | 2/22 | 3/22 | 0 |
| SONNET+TH-115 | arb-deep-001 s1 | 1/1 | 1/1 | 0 |
| SONNET+TH-115 | arb-deep-001 s2 | 1/1 | 1/1 | 0 |
| SONNET+TH-115 | arb-deep-001 s3 | 1/1 | 1/1 | 0 |
| SONNET+TH-115 | arb-deep-002 s1 | 0/1 | 0/1 | 0 |
| SONNET+TH-115 | arb-deep-002 s2 | 0/1 | 0/1 | 0 |
| SONNET+TH-115 | arb-deep-002 s3 | 0/1 | 0/1 | 0 |
| SONNET+TH-115 | arb-deep-004 s1 | 0/1 | 0/1 | 0 |
| SONNET+TH-115 | arb-deep-004 s2 | 0/1 | 0/1 | 0 |
| SONNET+TH-115 | arb-deep-004 s3 | 0/1 | 0/1 | 0 |
| SONNET+TH-115 | arb-deep-006 s1 | 0/1 | 0/1 | 0 |
| SONNET+TH-115 | arb-deep-006 s2 | 0/1 | 0/1 | 0 |
| SONNET+TH-115 | arb-deep-006 s3 | 0/1 | 0/1 | 0 |
| SONNET+TH-115 | arb-deep-007 s1 | 1/1 | 0/1 | 1 |
| SONNET+TH-115 | arb-deep-007 s2 | 0/1 | 0/1 | 0 |
| SONNET+TH-115 | arb-deep-007 s3 | 0/1 | 1/1 | 0 |
| SONNET+TH-115 | arb-deep-012 s1 | 0/1 | 0/1 | 0 |
| SONNET+TH-115 | arb-deep-012 s2 | 1/1 | 0/1 | 1 |
| SONNET+TH-115 | arb-deep-012 s3 | 0/1 | 0/1 | 0 |
| SONNET+TH-115 | arb-deep-014 s1 | 0/1 | 0/1 | 0 |
| SONNET+TH-115 | arb-deep-014 s2 | 0/1 | 0/1 | 0 |
| SONNET+TH-115 | arb-deep-014 s3 | 0/1 | 0/1 | 0 |
| SONNET+TH-115 | arb-deep-015 s1 | 1/1 | 1/1 | 0 |
| SONNET+TH-115 | arb-deep-015 s2 | 1/1 | 1/1 | 0 |
| SONNET+TH-115 | arb-deep-015 s3 | 1/1 | 1/1 | 0 |
| SONNET+TH-115 | arb-deep-018 s1 | 0/1 | 0/1 | 0 |
| SONNET+TH-115 | arb-deep-018 s2 | 0/1 | 0/1 | 0 |
| SONNET+TH-115 | arb-deep-018 s3 | 0/1 | 0/1 | 0 |
| SONNET+TH-115 | arb-deep-019 s1 | 0/1 | 0/1 | 0 |
| SONNET+TH-115 | arb-deep-019 s2 | 0/1 | 0/1 | 0 |
| SONNET+TH-115 | arb-deep-019 s3 | 0/1 | 0/1 | 0 |
| SONNET+TH-115 | arb-wide-001 s1 | 0/6 | 0/6 | 0 |
| SONNET+TH-115 | arb-wide-001 s2 | 0/6 | 0/6 | 0 |
| SONNET+TH-115 | arb-wide-001 s3 | 0/6 | 0/6 | 0 |
| SONNET+TH-115 | arb-wide-005 s1 | 2/20 | 2/20 | 0 |
| SONNET+TH-115 | arb-wide-005 s2 | 1/20 | 1/20 | 0 |
| SONNET+TH-115 | arb-wide-005 s3 | 2/20 | 2/20 | 0 |
| SONNET+TH-115 | arb-wide-007 s1 | 1/8 | 1/8 | 0 |
| SONNET+TH-115 | arb-wide-007 s2 | 0/8 | 0/8 | 0 |
| SONNET+TH-115 | arb-wide-007 s3 | 0/8 | 0/8 | 0 |
| SONNET+TH-115 | arb-wide-008 s1 | 2/4 | 2/4 | 0 |
| SONNET+TH-115 | arb-wide-008 s2 | 4/4 | 2/4 | 2 |
| SONNET+TH-115 | arb-wide-008 s3 | 1/4 | 3/4 | 0 |
| SONNET+TH-115 | arb-wide-011 s1 | 1/3 | 1/3 | 0 |
| SONNET+TH-115 | arb-wide-011 s2 | 0/3 | 0/3 | 0 |
| SONNET+TH-115 | arb-wide-011 s3 | 0/3 | 0/3 | 0 |
| SONNET+TH-115 | arb-wide-012 s1 | 3/8 | 4/8 | 0 |
| SONNET+TH-115 | arb-wide-012 s2 | 1/8 | 1/8 | 0 |
| SONNET+TH-115 | arb-wide-012 s3 | 1/8 | 1/8 | 0 |
| SONNET+TH-115 | arb-wide-016 s1 | 2/26 | 2/26 | 0 |
| SONNET+TH-115 | arb-wide-016 s2 | 4/26 | 4/26 | 0 |
| SONNET+TH-115 | arb-wide-016 s3 | 3/26 | 3/26 | 0 |
| SONNET+TH-115 | arb-wide-017 s1 | 4/18 | 4/18 | 0 |
| SONNET+TH-115 | arb-wide-017 s2 | 5/18 | 4/18 | 1 |
| SONNET+TH-115 | arb-wide-017 s3 | 6/18 | 8/18 | 0 |
| SONNET+TH-115 | arb-wide-018 s1 | 1/3 | 1/3 | 0 |
| SONNET+TH-115 | arb-wide-018 s2 | 2/3 | 2/3 | 0 |
| SONNET+TH-115 | arb-wide-018 s3 | 0/3 | 0/3 | 0 |
| SONNET+TH-115 | arb-wide-020 s1 | 7/22 | 6/22 | 1 |
| SONNET+TH-115 | arb-wide-020 s2 | 7/22 | 6/22 | 1 |
| SONNET+TH-115 | arb-wide-020 s3 | 9/22 | 9/22 | 0 |
