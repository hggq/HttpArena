FROM maven:3.9-eclipse-temurin-25 AS build
WORKDIR /app
COPY pom.xml .
# Resolve directly instead of go-offline because Netty's epoll POM has an optional
# transitive dependency with an unset ${os.detected...} classifier.
RUN mvn -B -q dependency:resolve dependency:resolve-plugins
COPY src ./src
# package compiles to target/classes and copies tinystruct, the Netty module and their jars into lib/
RUN mvn -B -q package -DskipTests

FROM eclipse-temurin:25-jre
WORKDIR /app
COPY --from=build /app/target/classes ./target/classes
COPY --from=build /app/lib ./lib
COPY entrypoint.sh ./entrypoint.sh
RUN sed -i 's/\r$//' entrypoint.sh && chmod +x entrypoint.sh \
    && java -cp "target/classes:lib/*" org.tinystruct.system.Dispatcher --version >/dev/null
EXPOSE 8080 8081
ENTRYPOINT ["./entrypoint.sh"]
