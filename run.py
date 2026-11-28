from app import create_app

app = create_app()

if __name__ == "__main__":
    # debug=True sirf development ke liye. Production mein kabhi nahi.
    app.run(debug=True)