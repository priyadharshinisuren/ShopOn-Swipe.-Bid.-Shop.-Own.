import os
os.environ.update(DATABASE_URL="sqlite:///./test_shopon.db", AUTO_MIGRATE="false", SEED_DEMO="false", ENV="dev", BCRYPT_ROUNDS="4",
                  UPLOAD_DIR="/tmp/shopon_test_uploads", RAZORPAY_KEY_ID="rzp_test_x", RAZORPAY_KEY_SECRET="secret", RAZORPAY_WEBHOOK_SECRET="whsec")
