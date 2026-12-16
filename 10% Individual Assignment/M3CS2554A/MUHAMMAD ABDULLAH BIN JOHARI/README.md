
# Image Processing with Python

A web-based image processing application built with Python, Flask, and Pillow, alongside performance benchmarking conducted using Apache Locust (Smoke, Load, Stress, and Soak Testing).

## Project Information

- **Course:** ITT440
- **Class:** M3CS2554A
- **Author:** Muhammad Abdullah Bin Johari
- **Student ID:** 2025231878

---

## Table of Contents

1. [Introduction](#10-introduction)
2. [Tools Selection Justification](#20-tools-selection-justification)
3. [Test Environment Setup](#30-test-environment-setup)
4. [Methodology & Performance Test Results](#40-methodology--performance-test-results)
   - [Smoke Test](#41-smoke-test)
   - [Load Test](#42-load-test)
   - [Stress Test](#43-stress-test)
   - [Soak Test](#44-soak-test)
5. [Raw Data Presentation and Result](#50-raw-data-presentation-and-result)
6. [Recommendations and Conclusion](#60-recommendations-and-conclusion)
7. [References and Video Demonstration](#70-references-and-video-demonstration)

---

## 1.0 Introduction

Image processing is widely used in photo editing, social media, websites, and digital photography to modify or enhance pictures through operations such as blurring, grayscale conversion, and resizing.

This project implements a lightweight Python web application capable of performing three core image processing operations:

- Gaussian Blur
- Grayscale Conversion
- Thumbnail Resizing

Users upload an image through a web interface, choose an effect, and view the processed output. Flask handles incoming HTTP requests, while Pillow performs the image transformations.

Because functional correctness does not guarantee scalability under concurrent traffic, Apache Locust was used to evaluate application behaviour across varying user loads. The tests measure response time, throughput (RPS), and failure rate under load, stress, and soak testing scenarios to identify potential performance bottlenecks.

## 2.0 Tools Selection Justification

Apache Locust was selected as the performance-testing tool for the following reasons:

- **Python-Native Scripting:** Test scenarios are written directly in Python, matching the application stack without requiring complex GUI configurations.
- **Actionable Metrics:** Provides real-time tracking of total requests, failure counts, response times (minimum, average, and maximum), and requests per second (RPS).
- **Multi-Scenario Flexibility:** Supports load testing (expected workloads), stress testing (high concurrent traffic), and soak testing (sustained workloads over extended durations) within a single tool.

## 3.0 Test Environment Setup

### Supported Image Operations

| Operation | Pillow Implementation | Description |
|---|---|---|
| Gaussian Blur | `ImageFilter.GaussianBlur(radius=2)` | Softens image details with a blur radius of 2. |
| Grayscale Conversion | `ImageOps.grayscale()` | Converts colour images into black-and-white grayscale. |
| Thumbnail Resizing | `image.thumbnail((800, 800))` | Scales images down to a maximum of 800 x 800 while preserving aspect ratio. |

### Software and Environment Specifications

| Component | Description |
|---|---|
| Programming Language | Python 3.15.2 |
| Web Framework | Flask |
| Image-Processing Library | Pillow |
| Performance-Testing Tool | Locust |
| Operating System | Windows |
| Test Target | Flask image-processing application |
| Target Address | `http://127.0.0.1:5000` |

### Quick Local Setup

**1. Create and activate a virtual environment**

```bash
python -m venv .venv
.venv\Scripts\activate
```

**2. Install dependencies**

```bash
pip install -r requirements.txt
```

**3. Run the Flask application**

```bash
python app.py
```

> **Note:** Both the Flask application and Locust were executed on the same local Windows machine. Results reflect local development performance rather than a production deployment.

## 4.0 Methodology & Performance Test Results

Before executing full performance benchmarks, a short smoke test was conducted to verify endpoint availability and basic image-processing functionality.

### 4.1 Smoke Test

**Configuration:** 2 simulated users | Duration: 30 seconds

**Summary:** 29 total requests, 0 failures, average response time of 114.4 ms.

| Type / Name | Requests | Fails | Average (ms) | Min (ms) | Max (ms) | Avg. Size (bytes) | RPS | Failures/s |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| GET /health | 5 | 0 | 5.14 | 5 | 6 | 16 | 0.17 | 0 |
| POST /api/process [blur] | 12 | 0 | 189.87 | 18 | 1213 | 7095 | 0.42 | 0 |
| POST /api/process [grayscale] | 5 | 0 | 54.18 | 4 | 86 | 2358 | 0.17 | 0 |
| POST /api/process [thumbnail] | 7 | 0 | 106.07 | 10 | 1276 | 6073 | 0.24 | 0 |
| **Aggregated** | **29** | **0** | **114.45** | **2** | **1348** | **8088** | **1.00** | **0** |

### 4.2 Load Test

**Configuration:** 10 simulated users (spawn rate: 2 users/sec) | Duration: 5 minutes

**Summary:** 1,403 total requests, 0 failures, average response time of 114.62 ms, and mean throughput of 4.70 RPS.

| Type / Name | Requests | Fails | Average (ms) | Min (ms) | Max (ms) | Avg. Size (bytes) | RPS | Failures/s |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| GET /health | 229 | 0 | 6.13 | 4 | 20 | 16 | 0.77 | 0 |
| POST /api/process [blur] | 397 | 0 | 220.63 | 16 | 830 | 7095 | 1.33 | 0 |
| POST /api/process [grayscale] | 379 | 0 | 60.23 | 5 | 219 | 2358 | 1.27 | 0 |
| POST /api/process [thumbnail] | 398 | 0 | 123.10 | 9 | 232 | 6073 | 1.33 | 0 |
| **Aggregated** | **1403** | **0** | **114.62** | **4** | **3024** | **3679** | **4.70** | **0** |

### 4.3 Stress Test

**Configuration:** Ramped up to 20 simulated users.

**Summary:** 1,399 total requests, 0 failures, average response time of 111.25 ms, and average throughput of 5.82 RPS. The application remained responsive throughout the test without reaching a breaking point.

| Type / Name | Requests | Fails | Average (ms) | Min (ms) | Max (ms) | Avg. Size (bytes) | RPS | Failures/s |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| GET /health | 265 | 0 | 6.36 | 5 | 19 | 16 | 1.10 | 0 |
| POST /api/process [blur] | 387 | 0 | 220.29 | 19 | 727 | 7095 | 1.61 | 0 |
| POST /api/process [grayscale] | 367 | 0 | 59.34 | 5 | 176 | 2358 | 1.53 | 0 |
| POST /api/process [thumbnail] | 380 | 0 | 123.48 | 10 | 817 | 6073 | 1.58 | 0 |
| **Aggregated** | **1399** | **0** | **111.25** | **5** | **2794** | **2313** | **5.82** | **0** |

### 4.4 Soak Test

**Configuration:** 5 simulated users | Duration: 30 minutes

**Summary:** 4,251 total requests, 0 failures, average response time of 108.68 ms, and mean throughput of 2.36 RPS.

| Type / Name | Requests | Fails | Average (ms) | Min (ms) | Max (ms) | Avg. Size (bytes) | RPS | Failures/s |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| GET /health | 720 | 0 | 6.20 | 5 | 106 | 16 | 0.40 | 0 |
| POST /api/process [blur] | 1213 | 0 | 211.45 | 15 | 1400 | 7095 | 0.67 | 0 |
| POST /api/process [grayscale] | 1191 | 0 | 56.75 | 4 | 377 | 2358 | 0.66 | 0 |
| POST /api/process [thumbnail] | 1127 | 0 | 118.41 | 8 | 2165 | 6073 | 0.63 | 0 |
| **Aggregated** | **4251** | **0** | **108.68** | **5** | **4004** | **2957** | **2.36** | **0** |

## 5.0 Raw Data Presentation and Result

### Soak Test Operation Comparison (30 Minutes)

| Operation | Total Requests | Failed Requests | Average Response Time |
|---|---:|---:|---:|
| Gaussian Blur | 1,213 | 0 | 211.45 ms |
| Grayscale | 1,191 | 0 | 56.75 ms |
| Thumbnail | 1,127 | 0 | 118.41 ms |
| **Overall (including /health)** | **4,251** | **0** | **108.68 ms** |

### Key Findings

- **Zero Failures:** All three image-processing endpoints handled 4,251 requests over 30 minutes without a single failed request.
- **Fastest Operation:** Grayscale conversion was the fastest operation, averaging 56.75 ms.
- **Slowest Operation:** Gaussian blur averaged 211.45 ms, approximately 3.7 times slower than grayscale conversion. Therefore, it is the primary target for performance optimization.

## 6.0 Recommendations and Conclusion

### Recommendations

1. **Optimize Gaussian Blur:** Investigate faster filtering parameters or alternative processing approaches to reduce its 211.45 ms average latency.
2. **Enforce Upload Size Validation:** Strictly validate uploaded file sizes to prevent oversized images from increasing processing latency and memory consumption.
3. **Monitor System Resources:** Track CPU and RAM utilization alongside response times in future tests.
4. **Use a Production WSGI Server:** Deploy behind a production-grade server (e.g., Gunicorn or Waitress) rather than Flask's built-in development server before public release.

### Conclusion

This project successfully demonstrated the development and performance testing of a Python image-processing web application using Flask, Pillow, and Locust. Across smoke, load, stress, and a 30-minute soak test involving 4,251 requests, the application achieved a 0% failure rate. Grayscale conversion proved to be the fastest operation, while Gaussian blur was the most computationally expensive. Overall, the application performed reliably during the tests, although further optimization could improve its processing speed and performance.

## 7.0 References and Video Demonstration

### References

- [Locust Documentation](https://docs.locust.io/)
- [Flask Documentation](https://flask.palletsprojects.com/)
- [Pillow Documentation](https://pillow.readthedocs.io/)

### Video Demonstration

**Image Processing With Python (YouTube)**

Youtube Link: https://www.youtube.com/watch?si=vTQhKlK2E3jYpL48&v=aSVeTWgjrL4&feature=youtu.be
